//! The install screen: the Mixtap3 logo completing itself while the installer
//! runs underneath.
//!
//! The logo is the cassette mark of `assets/logo-mark.svg`, drawn with half
//! blocks (two pixels per cell), next to the MIXTAP3 wordmark in block
//! characters, so it stays crisp at any terminal size. It starts as a faint
//! outline and a sweep of colour fills it from left to right as the install
//! progresses; the reels turn and the tape runs while work is going on.
//!
//! While the screen is up, the installer's own output and the output of every
//! command it runs are captured: file descriptors 0, 1 and 2 are pointed at the
//! install log (stdin at /dev/null, so no hidden prompt can hang the install),
//! and the screen is drawn on a private copy of the terminal. Only the logo, the
//! current step and a one-line activity hint are shown. Set `MIXTAP3_VERBOSE=1`
//! to see every command instead.
//!
//! Nothing changes unless stdout is a terminal that is large enough, `TERM` is
//! not `dumb`, and `NO_COLOR`, `MIXTAP3_PLAIN` and `MIXTAP3_VERBOSE` are unset.
//! In every other case the installer prints exactly what it printed before.

use std::fs::{self, OpenOptions};
use std::io::{self, IsTerminal, Write};
use std::os::fd::AsRawFd;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

type Rgb = (u8, u8, u8);

/// The mark of `assets/logo-mark.svg` (the README logo) as a pixel map: a
/// rounded cassette with two reels and the tape under them. Each terminal
/// cell shows two pixels stacked with half blocks, so the 12 rows fill the
/// six rows of the wordmark. `#` border, `.` body, `o` reel, `*` hub,
/// `=` tape, space outside.
const MARK: [&str; 12] = [
    "  ###########  ",
    " #...........# ",
    "#..ooo...ooo..#",
    "#.o...o.o...o.#",
    "#.o.*.o.o.*.o.#",
    "#.o...o.o...o.#",
    "#..ooo...ooo..#",
    "#.............#",
    "#.............#",
    "#..=========..#",
    " #...........# ",
    "  ###########  ",
];
const MARK_WIDTH: usize = 15;
/// Left column of each reel in `MARK`; reels span rows 2 to 6.
const REELS: [usize; 2] = [2, 8];
const REEL_TOP: usize = 2;
/// The pixels of a reel's rim, clockwise from the top, relative to its corner.
const RIM: [(usize, usize); 12] = [
    (0, 1),
    (0, 2),
    (0, 3),
    (1, 4),
    (2, 4),
    (3, 4),
    (4, 3),
    (4, 2),
    (4, 1),
    (3, 0),
    (2, 0),
    (1, 0),
];

/// Wordmark glyphs, six rows each, in the "ANSI shadow" block style.
const GLYPHS: [[&str; 6]; 7] = [
    // M
    [
        "███╗   ███╗",
        "████╗ ████║",
        "██╔████╔██║",
        "██║╚██╔╝██║",
        "██║ ╚═╝ ██║",
        "╚═╝     ╚═╝",
    ],
    // I
    ["██╗", "██║", "██║", "██║", "██║", "╚═╝"],
    // X
    [
        "██╗  ██╗",
        "╚██╗██╔╝",
        " ╚███╔╝ ",
        " ██╔██╗ ",
        "██╔╝ ██╗",
        "╚═╝  ╚═╝",
    ],
    // T
    [
        "████████╗",
        "╚══██╔══╝",
        "   ██║   ",
        "   ██║   ",
        "   ██║   ",
        "   ╚═╝   ",
    ],
    // A
    [
        " █████╗ ",
        "██╔══██╗",
        "███████║",
        "██╔══██║",
        "██║  ██║",
        "╚═╝  ╚═╝",
    ],
    // P
    [
        "██████╗ ",
        "██╔══██╗",
        "██████╔╝",
        "██╔═══╝ ",
        "██║     ",
        "╚═╝     ",
    ],
    // 3
    [
        "██████╗ ",
        "╚════██╗",
        " █████╔╝",
        " ╚═══██╗",
        "██████╔╝",
        "╚═════╝ ",
    ],
];

const GAP: usize = 3;

/// Which logo fits: the cassette with the wordmark, the wordmark alone, or
/// nothing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Layout {
    Full,
    Wordmark,
}

/// The wordmark as rows of characters.
pub(crate) fn wordmark() -> Vec<Vec<char>> {
    (0..6)
        .map(|row| GLYPHS.iter().flat_map(|glyph| glyph[row].chars()).collect())
        .collect()
}

/// Columns taken by the mark and the gap after it.
fn mark_columns(layout: Layout) -> usize {
    match layout {
        Layout::Full => MARK_WIDTH + GAP,
        Layout::Wordmark => 0,
    }
}

fn art_width(layout: Layout) -> usize {
    mark_columns(layout) + wordmark()[0].len()
}

/// Rows the screen uses: logo, blank, status, activity, blank, hint.
const BLOCK_ROWS: usize = 6 + 5;

fn pick(rows: usize, cols: usize) -> Option<Layout> {
    if rows < BLOCK_ROWS + 2 {
        return None;
    }
    [Layout::Full, Layout::Wordmark]
        .into_iter()
        .find(|layout| cols >= art_width(*layout) + 4)
}

// ── colours ─────────────────────────────────────────────────────────────────

/// Gradient across the logo, from the brand violet to a soft lilac.
const STOPS: [Rgb; 3] = [(0x7f, 0x65, 0xcc), (0x9b, 0x86, 0xe8), (0xc9, 0xa8, 0xff)];
const GHOST_SOLID: Rgb = (0x2f, 0x2b, 0x44);
const GHOST_LINE: Rgb = (0x26, 0x23, 0x37);
/// The mark's colours, from `assets/logo-mark.svg`. The border is a little
/// brighter than in the SVG so the card shows on dark terminals.
const BODY: Rgb = (0x15, 0x13, 0x26);
const BORDER: Rgb = (0x3a, 0x35, 0x62);
const REEL: Rgb = (0x9b, 0x86, 0xe8);
const TAPE: Rgb = (0x7f, 0x65, 0xcc);

fn mix(a: Rgb, b: Rgb, amount: f32) -> Rgb {
    let amount = amount.clamp(0.0, 1.0);
    let lerp = |from: u8, to: u8| {
        (f32::from(from) + (f32::from(to) - f32::from(from)) * amount).round() as u8
    };
    (lerp(a.0, b.0), lerp(a.1, b.1), lerp(a.2, b.2))
}

fn scale(rgb: Rgb, factor: f32) -> Rgb {
    mix((0, 0, 0), rgb, factor)
}

fn gradient(x: usize, width: usize) -> Rgb {
    let t = if width <= 1 {
        0.0
    } else {
        x as f32 / (width - 1) as f32
    };
    if t < 0.5 {
        mix(STOPS[0], STOPS[1], t * 2.0)
    } else {
        mix(STOPS[1], STOPS[2], (t - 0.5) * 2.0)
    }
}

fn colour_code(rgb: Rgb, truecolor: bool) -> String {
    if truecolor {
        format!("38;2;{};{};{}", rgb.0, rgb.1, rgb.2)
    } else {
        format!("38;5;{}", to_256(rgb))
    }
}

fn background_code(rgb: Option<Rgb>, truecolor: bool) -> String {
    match rgb {
        None => "49".to_string(),
        Some(rgb) if truecolor => format!("48;2;{};{};{}", rgb.0, rgb.1, rgb.2),
        Some(rgb) => format!("48;5;{}", to_256(rgb)),
    }
}

/// Nearest xterm-256 colour, for terminals without truecolor.
fn to_256(rgb: Rgb) -> u8 {
    let (r, g, b) = rgb;
    if r.abs_diff(g) < 10 && g.abs_diff(b) < 10 {
        let level = ((u16::from(r) + u16::from(g) + u16::from(b)) / 3) as u8;
        if level < 8 {
            return 16;
        }
        if level > 248 {
            return 231;
        }
        return 232 + ((u16::from(level) - 8) * 24 / 247) as u8;
    }
    let cube = |value: u8| (u16::from(value) * 5 / 255) as u8;
    16 + 36 * cube(r) + 6 * cube(g) + cube(b)
}

/// Where the sweep of colour is, in columns, and how much the leading edge
/// glows right now.
struct Sweep {
    edge: f32,
    pulse: f32,
    done: bool,
}

impl Sweep {
    fn lit(&self, x: usize) -> bool {
        self.done || (x as f32) < self.edge
    }

    /// The leading edge of the sweep glows.
    fn glow(&self, x: usize, rgb: Rgb) -> Rgb {
        let behind = self.edge - x as f32;
        if self.done || !(0.0..3.0).contains(&behind) {
            return rgb;
        }
        mix(
            rgb,
            (255, 255, 255),
            (1.0 - behind / 3.0) * (0.35 + 0.35 * self.pulse),
        )
    }
}

/// Colour of one pixel of the mark, or `None` where the terminal shows
/// through.
fn mark_pixel(row: usize, col: usize, sweep: &Sweep, tick: usize) -> Option<Rgb> {
    let c = MARK[row].as_bytes()[col];
    let lit = sweep.lit(col);
    let rgb = match c {
        b'#' => {
            if lit {
                BORDER
            } else {
                GHOST_LINE
            }
        }
        // The body fills in with the rest but never glows: it is the card.
        b'.' => return lit.then_some(BODY),
        b'o' | b'*' => {
            if !lit {
                GHOST_SOLID
            } else if c == b'o' && !sweep.done && on_notch(row, col, tick) {
                // A darker notch runs round each rim, so the reels turn.
                scale(REEL, 0.4)
            } else {
                REEL
            }
        }
        b'=' => {
            if !lit {
                GHOST_SOLID
            } else if !sweep.done && col == 3 + (tick / 2) % 9 {
                // A glint runs along the tape from one reel to the other.
                mix(TAPE, (255, 255, 255), 0.4)
            } else {
                TAPE
            }
        }
        _ => return None,
    };
    Some(sweep.glow(col, rgb))
}

fn on_notch(row: usize, col: usize, tick: usize) -> bool {
    let first = (tick / 2) % RIM.len();
    REELS.iter().any(|&left| {
        [first, (first + 1) % RIM.len()].iter().any(|&index| {
            let (dy, dx) = RIM[index];
            row == REEL_TOP + dy && col == left + dx
        })
    })
}

/// One cell of the mark: the upper pixel drawn in the foreground of `▀`,
/// the lower one in its background (or the other way round with `▄`).
fn mark_cell(top: Option<Rgb>, bottom: Option<Rgb>) -> (char, Option<Rgb>, Option<Rgb>) {
    match (top, bottom) {
        (None, None) => (' ', None, None),
        (Some(top), None) => ('▀', Some(top), None),
        (None, Some(bottom)) => ('▄', Some(bottom), None),
        (Some(top), Some(bottom)) if top == bottom => ('█', Some(top), None),
        (Some(top), Some(bottom)) => ('▀', Some(top), Some(bottom)),
    }
}

/// Render the logo for a given progress. Every line is exactly as wide as the
/// art, ignoring escape sequences. Kept apart from the terminal for tests.
pub(crate) fn render_logo(
    layout: Layout,
    progress: f32,
    tick: usize,
    truecolor: bool,
) -> Vec<String> {
    let width = art_width(layout);
    let offset = mark_columns(layout);
    let progress = progress.clamp(0.0, 1.0);
    // The sweep runs a little past both ends so 0% is all outline and 100%
    // is all colour.
    let sweep = Sweep {
        edge: progress * (width as f32 + 6.0) - 3.0,
        pulse: 0.5 + 0.5 * (tick as f32 * 0.35).sin(),
        done: progress >= 1.0,
    };

    wordmark()
        .iter()
        .enumerate()
        .map(|(row, glyphs)| {
            let mut line = String::new();
            // The colours in force, so escape sequences are only written on
            // change. A blank cell only needs the right background.
            let mut fg_now = String::new();
            let mut bg_now = String::from("49");
            let mut paint = |line: &mut String, glyph: char, fg: Option<Rgb>, bg: Option<Rgb>| {
                let mut codes = Vec::new();
                let bg = background_code(bg, truecolor);
                if bg != bg_now {
                    codes.push(bg.clone());
                    bg_now = bg;
                }
                if let Some(fg) = fg.filter(|_| glyph != ' ') {
                    let fg = colour_code(fg, truecolor);
                    if fg != fg_now {
                        codes.push(fg.clone());
                        fg_now = fg;
                    }
                }
                if !codes.is_empty() {
                    line.push_str(&format!("\x1b[{}m", codes.join(";")));
                }
                line.push(glyph);
            };

            if layout == Layout::Full {
                for col in 0..MARK_WIDTH {
                    let top = mark_pixel(row * 2, col, &sweep, tick);
                    let bottom = mark_pixel(row * 2 + 1, col, &sweep, tick);
                    let (glyph, fg, bg) = mark_cell(top, bottom);
                    paint(&mut line, glyph, fg, bg);
                }
                for _ in 0..GAP {
                    paint(&mut line, ' ', None, None);
                }
            }

            for (index, &c) in glyphs.iter().enumerate() {
                if c == ' ' {
                    paint(&mut line, ' ', None, None);
                    continue;
                }
                let x = offset + index;
                let base = gradient(x, width);
                let solid = matches!(c, '█' | '▀' | '▄');
                let rgb = match (sweep.lit(x), solid) {
                    (true, true) => base,
                    (true, false) => scale(base, 0.62),
                    (false, true) => GHOST_SOLID,
                    (false, false) => GHOST_LINE,
                };
                let rgb = if sweep.lit(x) {
                    sweep.glow(x, rgb)
                } else {
                    rgb
                };
                paint(&mut line, c, Some(rgb), None);
            }
            line.push_str("\x1b[0m");
            line
        })
        .collect()
}

/// What the status lines under the logo show.
pub(crate) struct Status<'a> {
    pub(crate) progress: f32,
    pub(crate) step: usize,
    pub(crate) total: usize,
    pub(crate) label: &'a str,
    pub(crate) activity: &'a str,
    pub(crate) warnings: usize,
    pub(crate) hint: &'a str,
}

/// Status lines under the logo, each at most `width` columns wide.
pub(crate) fn render_status(width: usize, status: &Status) -> Vec<String> {
    let Status {
        progress,
        step,
        total,
        label,
        activity,
        warnings,
        hint,
    } = *status;
    let percent = format!(
        "{:>3}%",
        (progress.clamp(0.0, 1.0) * 100.0).round() as usize
    );
    let counter = if total == 0 || step == 0 {
        String::new()
    } else {
        format!("{step}/{total}  ")
    };
    let right = format!("{counter}{percent}");
    let room = width.saturating_sub(right.chars().count() + 3);
    let label = truncate(label, room);
    let padding = width.saturating_sub(2 + label.chars().count() + right.chars().count());
    let status = format!(
        "\x1b[1;38;5;141m▸\x1b[0m \x1b[1m{label}\x1b[0m{}\x1b[2m{right}\x1b[0m",
        " ".repeat(padding)
    );

    let activity = format!(
        "\x1b[2m  {}\x1b[0m",
        truncate(activity, width.saturating_sub(2))
    );

    let mut footer = String::new();
    let mut used = 0;
    if warnings > 0 {
        let text = if warnings == 1 {
            "⚠ 1 warning · ".to_string()
        } else {
            format!("⚠ {warnings} warnings · ")
        };
        used = text.chars().count();
        footer.push_str(&format!("\x1b[33m{text}\x1b[0m"));
    }
    footer.push_str(&format!(
        "\x1b[2m{}\x1b[0m",
        truncate(hint, width.saturating_sub(used))
    ));

    vec![status, activity, String::new(), footer]
}

fn truncate(text: &str, width: usize) -> String {
    let text = text.trim();
    if text.chars().count() <= width {
        return text.to_string();
    }
    if width == 0 {
        return String::new();
    }
    let mut out: String = text.chars().take(width - 1).collect();
    out.push('…');
    out
}

// ── progress ────────────────────────────────────────────────────────────────

/// A step of the pipeline and how much of the bar it is worth. `tau` is the
/// time constant, in seconds, of the slow creep inside the step, so long
/// steps keep moving without ever reaching the next one early.
#[derive(Clone, Copy)]
pub(crate) struct Step {
    pub(crate) title: &'static str,
    pub(crate) weight: f32,
    pub(crate) tau: f32,
}

struct State {
    layout: Layout,
    steps: Vec<Step>,
    step: usize,
    step_started: Instant,
    label: String,
    activity: String,
    warnings: usize,
    progress: f32,
    finishing: bool,
    tick: usize,
    size: (usize, usize),
    truecolor: bool,
    hint: String,
}

impl State {
    fn total_weight(&self) -> f32 {
        self.steps
            .iter()
            .map(|step| step.weight)
            .sum::<f32>()
            .max(0.001)
    }

    /// Where the colour should be now.
    fn target(&self) -> f32 {
        if self.finishing {
            return 1.0;
        }
        if self.step == 0 {
            return 0.0;
        }
        let index = self.step - 1;
        let total = self.total_weight();
        let start: f32 = self.steps[..index].iter().map(|step| step.weight).sum();
        let step = self.steps[index];
        let elapsed = self.step_started.elapsed().as_secs_f32();
        let creep = (1.0 - (-elapsed / step.tau.max(1.0)).exp()) * 0.9;
        (start + step.weight * creep) / total
    }
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

/// File descriptor of the terminal the screen draws on, or -1.
static TTY: AtomicI32 = AtomicI32::new(-1);
/// Message printed by the signal handler, prepared in advance because the
/// handler cannot allocate.
static INTERRUPT_MESSAGE: Mutex<Vec<u8>> = Mutex::new(Vec::new());

fn lock_state() -> std::sync::MutexGuard<'static, Option<State>> {
    STATE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn terminal_size(fd: i32) -> Option<(usize, usize)> {
    // SAFETY: TIOCGWINSZ only writes into the winsize struct we own.
    unsafe {
        let mut size: libc::winsize = std::mem::zeroed();
        if libc::ioctl(fd, libc::TIOCGWINSZ, &mut size) == 0 && size.ws_row > 0 && size.ws_col > 0 {
            return Some((size.ws_row as usize, size.ws_col as usize));
        }
    }
    None
}

fn truecolor_supported() -> bool {
    std::env::var("COLORTERM")
        .map(|value| value.contains("truecolor") || value.contains("24bit"))
        .unwrap_or(false)
}

fn env_set(name: &str) -> bool {
    std::env::var_os(name).is_some_and(|value| !value.is_empty() && value != "0")
}

fn usable() -> Option<((usize, usize), Layout)> {
    if !io::stdout().is_terminal()
        || env_set("MIXTAP3_PLAIN")
        || env_set("MIXTAP3_VERBOSE")
        || std::env::var_os("NO_COLOR").is_some()
    {
        return None;
    }
    if std::env::var("TERM")
        .map(|term| term == "dumb")
        .unwrap_or(false)
    {
        return None;
    }
    let size = terminal_size(libc::STDOUT_FILENO)?;
    pick(size.0, size.1).map(|layout| (size, layout))
}

fn emit(text: &str) {
    let fd = TTY.load(Ordering::Relaxed);
    if fd < 0 {
        return;
    }
    let mut bytes = text.as_bytes();
    while !bytes.is_empty() {
        // SAFETY: the buffer is valid for its length; fd is our own dup.
        let written = unsafe { libc::write(fd, bytes.as_ptr().cast(), bytes.len()) };
        if written <= 0 {
            break;
        }
        bytes = &bytes[written as usize..];
    }
}

/// Top row (1-based) and left column (0-based indent) of the block.
fn origin(state: &State) -> (usize, usize) {
    let (rows, cols) = state.size;
    let width = art_width(state.layout);
    let top = (rows.saturating_sub(BLOCK_ROWS) / 3).max(1);
    (top, cols.saturating_sub(width) / 2)
}

fn frame(state: &State) -> String {
    let (top, left) = origin(state);
    let indent = " ".repeat(left);
    let width = art_width(state.layout);
    let mut lines = render_logo(state.layout, state.progress, state.tick, state.truecolor);
    lines.push(String::new());
    let (label, step) = if state.finishing && state.progress >= 0.999 {
        ("Mixtap3 is ready".to_string(), state.steps.len())
    } else {
        (state.label.clone(), state.step)
    };
    lines.extend(render_status(
        width,
        &Status {
            progress: state.progress,
            step,
            total: state.steps.len(),
            label: &label,
            activity: &state.activity,
            warnings: state.warnings,
            hint: &state.hint,
        },
    ));
    let mut out = String::from("\x1b[?25l");
    for (index, line) in lines.iter().enumerate() {
        out.push_str(&format!("\x1b[{};1H\x1b[2K{indent}{line}", top + index));
    }
    out
}

extern "C" fn restore_on_signal(signal: libc::c_int) {
    let fd = TTY.load(Ordering::Relaxed);
    if fd >= 0 {
        if let Ok(message) = INTERRUPT_MESSAGE.try_lock() {
            // SAFETY: write is async-signal-safe and the buffer is valid.
            unsafe {
                libc::write(fd, message.as_ptr().cast(), message.len());
            }
        }
    }
    // SAFETY: _exit is async-signal-safe.
    unsafe { libc::_exit(128 + signal) }
}

/// The install log written while the screen is up.
pub(crate) fn log_path() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_STATE_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .or_else(|| {
            std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state"))
        })?;
    Some(base.join("mixtap3").join("install.log"))
}

fn tilde(path: &Path) -> String {
    if let Some(home) = std::env::var_os("HOME") {
        if let Ok(rest) = path.strip_prefix(&home) {
            return format!("~/{}", rest.display());
        }
    }
    path.display().to_string()
}

/// Keeps the logo on screen and the output captured. Dropping it restores the
/// terminal.
pub(crate) struct Cassette {
    stop: Arc<AtomicBool>,
    ticker: Option<JoinHandle<()>>,
    saved: [i32; 3],
    log: PathBuf,
    finished: bool,
}

impl Cassette {
    /// Start the screen. Returns `None` when the terminal cannot show it; the
    /// installer then prints its usual log.
    pub(crate) fn start(steps: &[Step]) -> Option<Self> {
        let (size, layout) = usable()?;
        let log = log_path()?;
        fs::create_dir_all(log.parent()?).ok()?;
        let log_file = OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&log)
            .ok()?;
        let null = OpenOptions::new().read(true).open("/dev/null").ok()?;

        let _ = io::stdout().flush();
        let _ = io::stderr().flush();
        // SAFETY: dup and dup2 only manipulate descriptors this process owns.
        let saved = unsafe {
            let saved = [
                libc::dup(libc::STDIN_FILENO),
                libc::dup(libc::STDOUT_FILENO),
                libc::dup(libc::STDERR_FILENO),
            ];
            if saved.iter().any(|fd| *fd < 0) {
                for fd in saved {
                    if fd >= 0 {
                        libc::close(fd);
                    }
                }
                return None;
            }
            // Never inherited by the commands the installer runs.
            for fd in saved {
                libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC);
            }
            saved
        };
        TTY.store(saved[1], Ordering::Relaxed);

        let hint = format!("Details: {}", tilde(&log));
        *INTERRUPT_MESSAGE
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = format!(
            "\x1b[0m\x1b[?25h\x1b[{};1H\n\nInstallation interrupted. Full log: {}\n",
            size.0,
            log.display()
        )
        .into_bytes();

        let state = State {
            layout,
            steps: steps.to_vec(),
            step: 0,
            step_started: Instant::now(),
            label: "Getting ready".to_string(),
            activity: String::new(),
            warnings: 0,
            progress: 0.0,
            finishing: false,
            tick: 0,
            size,
            truecolor: truecolor_supported(),
            hint,
        };
        emit("\x1b[2J\x1b[H");
        emit(&frame(&state));
        *lock_state() = Some(state);

        // From here on, everything the installer and its commands print goes
        // to the log.
        // SAFETY: the descriptors are valid for the duration of the calls.
        unsafe {
            libc::dup2(null.as_raw_fd(), libc::STDIN_FILENO);
            libc::dup2(log_file.as_raw_fd(), libc::STDOUT_FILENO);
            libc::dup2(log_file.as_raw_fd(), libc::STDERR_FILENO);
            libc::signal(
                libc::SIGINT,
                restore_on_signal as *const () as libc::sighandler_t,
            );
            libc::signal(
                libc::SIGTERM,
                restore_on_signal as *const () as libc::sighandler_t,
            );
        }

        let stop = Arc::new(AtomicBool::new(false));
        let flag = Arc::clone(&stop);
        let ticker = thread::spawn(move || {
            while !flag.load(Ordering::Relaxed) {
                thread::sleep(Duration::from_millis(80));
                let mut guard = lock_state();
                let Some(state) = guard.as_mut() else {
                    break;
                };
                state.tick = state.tick.wrapping_add(1);
                let target = state.target();
                let speed = if state.finishing { 0.12 } else { 0.06 };
                state.progress += (target - state.progress) * speed;
                if (target - state.progress).abs() < 0.002 {
                    state.progress = target;
                }
                let tty = TTY.load(Ordering::Relaxed);
                if let Some(size) = terminal_size(tty).filter(|size| *size != state.size) {
                    state.size = size;
                    if let Some(layout) = pick(size.0, size.1) {
                        state.layout = layout;
                    }
                    emit("\x1b[2J");
                }
                emit(&frame(state));
            }
        });

        Some(Self {
            stop,
            ticker: Some(ticker),
            saved,
            log,
            finished: false,
        })
    }

    /// Complete the logo, leave it on screen and hand the terminal back. The
    /// cursor is left under the logo, ready for the summary.
    pub(crate) fn finish(mut self) {
        if let Some(state) = lock_state().as_mut() {
            state.finishing = true;
            state.activity = String::new();
        }
        for _ in 0..60 {
            thread::sleep(Duration::from_millis(80));
            let done = lock_state()
                .as_ref()
                .map_or(true, |state| state.progress >= 0.999);
            if done {
                break;
            }
        }
        if let Some(state) = lock_state().as_mut() {
            state.progress = 1.0;
        }
        thread::sleep(Duration::from_millis(900));
        self.finished = true;
        self.shutdown();
    }

    fn shutdown(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(ticker) = self.ticker.take() {
            let _ = ticker.join();
        }
        let state = lock_state().take();
        let _ = io::stdout().flush();
        let _ = io::stderr().flush();
        if let Some(state) = &state {
            // Draw the last frame and park the cursor under the block.
            emit(&frame(state));
            let (top, _) = origin(state);
            emit(&format!("\x1b[{};1H\x1b[0m\x1b[?25h", top + BLOCK_ROWS));
        } else {
            emit("\x1b[0m\x1b[?25h");
        }
        if self.saved[0] >= 0 {
            // SAFETY: restoring the descriptors saved in `start`.
            unsafe {
                libc::dup2(self.saved[0], libc::STDIN_FILENO);
                libc::dup2(self.saved[1], libc::STDOUT_FILENO);
                libc::dup2(self.saved[2], libc::STDERR_FILENO);
                for fd in self.saved {
                    libc::close(fd);
                }
                libc::signal(libc::SIGINT, libc::SIG_DFL);
                libc::signal(libc::SIGTERM, libc::SIG_DFL);
            }
            TTY.store(-1, Ordering::Relaxed);
            self.saved = [-1; 3];
            if !self.finished {
                eprintln!(
                    "\nThe installation stopped early. Full log: {}",
                    self.log.display()
                );
            }
        }
    }
}

impl Drop for Cassette {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Move the colour to the given step. Does nothing when no screen is up.
pub(crate) fn step(title: &str) {
    let mut guard = lock_state();
    let Some(state) = guard.as_mut() else {
        return;
    };
    let Some(index) = state.steps.iter().position(|step| step.title == title) else {
        return;
    };
    state.step = index + 1;
    state.step_started = Instant::now();
    state.label = title.to_string();
    state.activity = String::new();
}

/// Show what the installer is doing right now, under the step name.
pub(crate) fn activity(message: &str) {
    if let Some(state) = lock_state().as_mut() {
        state.activity = message.to_string();
    }
}

/// Count a warning; they are listed again in the summary.
pub(crate) fn warning() {
    if let Some(state) = lock_state().as_mut() {
        state.warnings += 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn visible(line: &str) -> String {
        let mut out = String::new();
        let mut chars = line.chars();
        while let Some(c) = chars.next() {
            if c == '\x1b' {
                for next in chars.by_ref() {
                    if next.is_ascii_alphabetic() {
                        break;
                    }
                }
            } else {
                out.push(c);
            }
        }
        out
    }

    #[test]
    fn every_glyph_row_has_the_same_width() {
        for glyph in &GLYPHS {
            let width = glyph[0].chars().count();
            for row in glyph {
                assert_eq!(row.chars().count(), width, "{row:?}");
            }
        }
    }

    #[test]
    fn the_mark_matches_the_readme_logo() {
        for row in MARK {
            assert_eq!(row.len(), MARK_WIDTH, "{row:?}");
        }
        // Two reels, each a rim of twelve pixels round a hub, and the tape.
        let count = |c: char| MARK.iter().map(|row| row.matches(c).count()).sum::<usize>();
        assert_eq!(count('o'), 2 * RIM.len());
        assert_eq!(count('*'), 2);
        assert!(count('=') > 5);
        for left in REELS {
            for (dy, dx) in RIM {
                assert_eq!(MARK[REEL_TOP + dy].as_bytes()[left + dx], b'o');
            }
            assert_eq!(MARK[REEL_TOP + 2].as_bytes()[left + 2], b'*');
        }
    }

    #[test]
    fn the_wordmark_reads_mixtap3() {
        let rows = wordmark();
        let first: String = rows[0].iter().collect();
        assert_eq!(
            first,
            "███╗   ███╗██╗██╗  ██╗████████╗ █████╗ ██████╗ ██████╗ "
        );
        assert_eq!(art_width(Layout::Wordmark), 55);
        assert_eq!(art_width(Layout::Full), MARK_WIDTH + GAP + 55);
    }

    #[test]
    fn every_frame_keeps_its_shape() {
        for layout in [Layout::Full, Layout::Wordmark] {
            let width = art_width(layout);
            for progress in [0.0, 0.25, 0.6, 1.0] {
                for tick in 0..6 {
                    let lines = render_logo(layout, progress, tick, true);
                    assert_eq!(lines.len(), 6);
                    for line in &lines {
                        assert_eq!(visible(line).chars().count(), width);
                    }
                }
            }
        }
    }

    fn lit_cells(lines: &[String]) -> usize {
        lines
            .iter()
            .map(|line| line.matches("38;2;").filter(|_| true).count())
            .sum::<usize>()
            - lines
                .iter()
                .map(|line| {
                    line.matches(&format!(
                        "38;2;{};{};{}",
                        GHOST_SOLID.0, GHOST_SOLID.1, GHOST_SOLID.2
                    ))
                    .count()
                        + line
                            .matches(&format!(
                                "38;2;{};{};{}",
                                GHOST_LINE.0, GHOST_LINE.1, GHOST_LINE.2
                            ))
                            .count()
                })
                .sum::<usize>()
    }

    #[test]
    fn colour_sweeps_in_with_progress() {
        let ghost = render_logo(Layout::Full, 0.0, 0, true).join("");
        assert!(!ghost.contains(&format!(
            "38;2;{};{};{}",
            STOPS[2].0, STOPS[2].1, STOPS[2].2
        )));
        let half = lit_cells(&render_logo(Layout::Full, 0.5, 0, true));
        let full = lit_cells(&render_logo(Layout::Full, 1.0, 0, true));
        assert!(half > 0);
        assert!(full > half);
        let done = render_logo(Layout::Full, 1.0, 0, true).join("");
        assert!(!done.contains(&format!(
            "38;2;{};{};{}",
            GHOST_SOLID.0, GHOST_SOLID.1, GHOST_SOLID.2
        )));
        let reel = format!("38;2;{};{};{}", REEL.0, REEL.1, REEL.2);
        assert!(done.contains(&reel));
        assert!(!ghost.contains(&reel));
    }

    #[test]
    fn reels_spin_while_installing() {
        // The notch on the rims moves; once done the reels stand still.
        let a = render_logo(Layout::Full, 0.6, 0, true).join("");
        let b = render_logo(Layout::Full, 0.6, 2, true).join("");
        assert_ne!(a, b);
        let a = render_logo(Layout::Full, 1.0, 0, true).join("");
        let b = render_logo(Layout::Full, 1.0, 2, true).join("");
        assert_eq!(a, b);
    }

    #[test]
    fn status_fits_the_logo_width() {
        let lines = render_status(
            55,
            &Status {
                progress: 0.42,
                step: 2,
                total: 7,
                label: "A very long step label that will not fit at all in here",
                activity: "installing something rather long that goes on and on and on",
                warnings: 3,
                hint: "Details: ~/.local/state/mixtap3/install.log",
            },
        );
        for line in &lines {
            assert!(visible(line).chars().count() <= 55, "{}", visible(line));
        }
        assert!(visible(&lines[0]).contains("42%"));
        assert!(visible(&lines[0]).contains("2/7"));
        assert!(visible(&lines[3]).contains("3 warnings"));
    }

    #[test]
    fn layout_depends_on_the_terminal_size() {
        assert_eq!(pick(30, 120), Some(Layout::Full));
        assert_eq!(pick(30, 70), Some(Layout::Wordmark));
        assert_eq!(pick(30, 50), None);
        assert_eq!(pick(10, 120), None);
    }

    #[test]
    fn progress_creeps_within_a_step_but_never_past_it() {
        let state = State {
            layout: Layout::Full,
            steps: vec![
                Step {
                    title: "a",
                    weight: 1.0,
                    tau: 1.0,
                },
                Step {
                    title: "b",
                    weight: 1.0,
                    tau: 1.0,
                },
            ],
            step: 1,
            step_started: Instant::now() - Duration::from_secs(600),
            label: String::new(),
            activity: String::new(),
            warnings: 0,
            progress: 0.0,
            finishing: false,
            tick: 0,
            size: (40, 120),
            truecolor: true,
            hint: String::new(),
        };
        let target = state.target();
        assert!(target > 0.4 && target < 0.5, "{target}");
    }

    #[test]
    fn helpers_are_no_ops_without_a_screen() {
        step("Packages");
        activity("x");
        warning();
        assert!(lock_state().is_none());
    }

    #[test]
    fn nearest_256_colour_is_sane() {
        assert_eq!(to_256((0, 0, 0)), 16);
        assert_eq!(to_256((255, 255, 255)), 231);
        assert_eq!(to_256((255, 0, 0)), 196);
    }
}

#[cfg(test)]
mod preview {
    use super::*;

    /// Writes sample frames for a visual check:
    /// MIXTAP3_PREVIEW=/path cargo test --bins preview -- --ignored
    #[test]
    #[ignore]
    fn dump_frames() {
        let Some(path) = std::env::var_os("MIXTAP3_PREVIEW") else {
            return;
        };
        let mut out = String::new();
        for (progress, tick, label, activity) in [
            (0.0, 0, "Getting ready", ""),
            (
                0.38,
                3,
                "Packages",
                "Installing dependencies from official repositories...",
            ),
            (0.72, 6, "Theme and desktop", "Configuring SDDM theme..."),
            (1.0, 0, "Mixtap3 is ready", ""),
        ] {
            for line in render_logo(Layout::Full, progress, tick, true) {
                out.push_str(&line);
                out.push('\n');
            }
            out.push('\n');
            for line in render_status(
                art_width(Layout::Full),
                &Status {
                    progress,
                    step: if progress >= 1.0 { 7 } else { 2 },
                    total: 7,
                    label,
                    activity,
                    warnings: usize::from(progress > 0.5),
                    hint: "Details: ~/.local/state/mixtap3/install.log",
                },
            ) {
                out.push_str(&line);
                out.push('\n');
            }
            out.push_str("\n\n");
        }
        fs::write(path, out).expect("write preview");
    }
}

#[cfg(test)]
mod pty {
    use super::*;

    /// Needs a real terminal: run it under `script`, for example
    /// script -qc "cargo test --bins pty -- --ignored --nocapture" out.txt
    #[test]
    #[ignore]
    fn commands_print_to_the_log_not_the_screen() {
        if !io::stdout().is_terminal() {
            return;
        }
        let state = tempfile::tempdir().expect("tempdir");
        std::env::set_var("XDG_STATE_HOME", state.path());
        std::env::set_var("COLORTERM", "truecolor");
        let steps = [
            Step {
                title: "One",
                weight: 1.0,
                tau: 1.0,
            },
            Step {
                title: "Two",
                weight: 1.0,
                tau: 1.0,
            },
        ];
        let screen = Cassette::start(&steps).expect("screen");
        step("One");
        crate::ui::info("visible-as-activity");
        let status = std::process::Command::new("sh")
            .args([
                "-c",
                "echo hidden-stdout; echo hidden-stderr >&2; read x; echo read=$?",
            ])
            .status()
            .expect("run");
        assert!(status.success());
        println!("hidden-println");
        thread::sleep(Duration::from_millis(400));
        step("Two");
        screen.finish();
        println!("after-the-screen");

        let log = fs::read_to_string(state.path().join("mixtap3/install.log")).expect("log");
        for needle in [
            "hidden-stdout",
            "hidden-stderr",
            "hidden-println",
            "read=1",
            "visible-as-activity",
        ] {
            assert!(
                log.contains(needle),
                "{needle} missing from the log:\n{log}"
            );
        }
        assert!(!log.contains("after-the-screen"));
    }
}
