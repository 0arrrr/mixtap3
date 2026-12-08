//! The Mixtap3 logo, drawn at the top of the terminal during `mixtap3 install`.
//!
//! The logo is the same artwork as `assets/logo.svg`, rasterised once into a
//! pixel grid (see `cli/assets/gen_logo.py`) and printed with half-block
//! characters, two pixel rows per terminal row. It starts grey and is coloured
//! from left to right as the install percentage grows.
//!
//! The logo is pinned to the first rows of the screen with an ANSI scroll
//! region, so the installer output keeps scrolling underneath it. A background
//! thread keeps the leading edge of the colour shimmering while long commands
//! run, so the screen never looks frozen.
//!
//! Nothing is drawn unless stdout is a terminal that is large enough, `TERM`
//! is not `dumb`, and `NO_COLOR` and `MIXTAP3_PLAIN` are unset. In every other
//! case the installer prints exactly what it printed before.

use std::io::{self, IsTerminal, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

/// A rasterised logo: `width` x `height` RGBA pixels, not premultiplied.
#[derive(Clone, Copy)]
pub(crate) struct Raster {
    width: usize,
    height: usize,
    pixels: &'static [u8],
}

impl Raster {
    fn parse(data: &'static [u8]) -> Self {
        let width = u16::from_le_bytes([data[0], data[1]]) as usize;
        let height = u16::from_le_bytes([data[2], data[3]]) as usize;
        let pixels = &data[4..];
        assert_eq!(pixels.len(), width * height * 4, "corrupt logo raster");
        assert_eq!(height % 2, 0, "logo height must be even");
        Self {
            width,
            height,
            pixels,
        }
    }

    /// Terminal rows used by the logo.
    fn rows(&self) -> usize {
        self.height / 2
    }

    fn pixel(&self, x: usize, y: usize) -> Pixel {
        let at = (y * self.width + x) * 4;
        Pixel {
            rgb: (self.pixels[at], self.pixels[at + 1], self.pixels[at + 2]),
            opaque: self.pixels[at + 3] >= 128,
        }
    }
}

#[derive(Clone, Copy)]
struct Pixel {
    rgb: Rgb,
    opaque: bool,
}

type Rgb = (u8, u8, u8);

fn large() -> Raster {
    Raster::parse(include_bytes!("../assets/logo_large.rgba"))
}

fn small() -> Raster {
    Raster::parse(include_bytes!("../assets/logo_small.rgba"))
}

/// Rows kept free for the installer log under the logo.
const LOG_ROWS: usize = 10;
const SIDE_MARGIN: usize = 2;

/// Pick the biggest logo that fits the terminal, or `None` when none does.
fn pick(rows: usize, cols: usize) -> Option<Raster> {
    [large(), small()]
        .into_iter()
        .find(|raster| cols >= raster.width + SIDE_MARGIN && rows >= height(raster) + LOG_ROWS)
}

/// Rows the pinned area uses: the logo, the status line and a blank row.
fn height(raster: &Raster) -> usize {
    raster.rows() + 2
}

struct State {
    raster: Raster,
    steps: Vec<String>,
    step: usize,
    label: String,
    progress: f32,
    target: f32,
    tick: usize,
    size: (usize, usize),
    truecolor: bool,
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

fn lock_state() -> std::sync::MutexGuard<'static, Option<State>> {
    STATE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// The colour a pixel has before the install reaches it: a dim grey, still
/// readable so the outline of the logo is visible from the first frame.
fn grey(rgb: Rgb) -> Rgb {
    let luma = 0.30 * f32::from(rgb.0) + 0.59 * f32::from(rgb.1) + 0.11 * f32::from(rgb.2);
    let value = (luma * 0.55 + 38.0).min(255.0) as u8;
    (value, value, value)
}

fn mix(a: Rgb, b: Rgb, amount: f32) -> Rgb {
    let lerp = |from: u8, to: u8| {
        (f32::from(from) + (f32::from(to) - f32::from(from)) * amount).round() as u8
    };
    (lerp(a.0, b.0), lerp(a.1, b.1), lerp(a.2, b.2))
}

/// Colour of the pixel in column `x` for the given progress.
fn shade(rgb: Rgb, x: usize, width: usize, progress: f32, tick: usize) -> Rgb {
    if progress >= 1.0 {
        return rgb;
    }
    let edge = progress * width as f32;
    let column = x as f32 + 0.5;
    if column > edge {
        return grey(rgb);
    }
    // A soft glow follows the leading edge and pulses with the animation.
    let distance = edge - column;
    let pulse = 0.5 + 0.5 * ((tick as f32) * 0.5).sin();
    let glow = (1.0 - distance / 5.0).clamp(0.0, 1.0) * (0.25 + 0.3 * pulse);
    mix(rgb, (255, 255, 255), glow)
}

fn colour_code(layer: &str, rgb: Rgb, truecolor: bool) -> String {
    if truecolor {
        format!("{layer};2;{};{};{}", rgb.0, rgb.1, rgb.2)
    } else {
        format!("{layer};5;{}", to_256(rgb))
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

/// Pure frame renderer, kept apart from the terminal so it can be tested.
///
/// Returns the logo rows followed by the status line and a blank line. Every
/// line is exactly `raster.width` columns wide, ignoring escape sequences.
pub(crate) fn render(
    raster: &Raster,
    progress: f32,
    tick: usize,
    step: usize,
    total: usize,
    label: &str,
    truecolor: bool,
) -> Vec<String> {
    let progress = progress.clamp(0.0, 1.0);
    let mut lines = Vec::with_capacity(height(raster));

    for row in 0..raster.rows() {
        let mut line = String::new();
        for x in 0..raster.width {
            let top = raster.pixel(x, row * 2);
            let bottom = raster.pixel(x, row * 2 + 1);
            let top_rgb = shade(top.rgb, x, raster.width, progress, tick);
            let bottom_rgb = shade(bottom.rgb, x, raster.width, progress, tick);
            match (top.opaque, bottom.opaque) {
                (false, false) => line.push_str("\x1b[0m "),
                (true, false) => line.push_str(&format!(
                    "\x1b[0;{}m▀",
                    colour_code("38", top_rgb, truecolor)
                )),
                (false, true) => line.push_str(&format!(
                    "\x1b[0;{}m▄",
                    colour_code("38", bottom_rgb, truecolor)
                )),
                (true, true) => line.push_str(&format!(
                    "\x1b[0;{};{}m▀",
                    colour_code("38", top_rgb, truecolor),
                    colour_code("48", bottom_rgb, truecolor)
                )),
            }
        }
        line.push_str("\x1b[0m");
        lines.push(line);
    }

    let percent = (progress * 100.0).round() as usize;
    let status = if total == 0 {
        label.to_string()
    } else {
        format!("{label} · {step}/{total}")
    };
    let percent_text = format!("{percent:>3}%");
    let room = raster.width.saturating_sub(percent_text.len() + 3);
    let mut status: String = status.chars().take(room).collect();
    let padding = raster.width - 2 - status.chars().count() - percent_text.len();
    status.push_str(&" ".repeat(padding));
    lines.push(format!(
        "\x1b[38;5;141m▸\x1b[0m {status}\x1b[2m{percent_text}\x1b[0m"
    ));
    lines.push(String::new());
    lines
}

fn terminal_size() -> Option<(usize, usize)> {
    // SAFETY: TIOCGWINSZ only writes into the winsize struct we own.
    unsafe {
        let mut size: libc::winsize = std::mem::zeroed();
        if libc::ioctl(libc::STDOUT_FILENO, libc::TIOCGWINSZ, &mut size) == 0
            && size.ws_row > 0
            && size.ws_col > 0
        {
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

fn usable() -> Option<((usize, usize), Raster)> {
    if !io::stdout().is_terminal()
        || std::env::var_os("MIXTAP3_PLAIN").is_some()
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
    let size = terminal_size()?;
    pick(size.0, size.1).map(|raster| (size, raster))
}

fn draw(state: &State, full: bool) -> String {
    let (rows, cols) = state.size;
    let raster = &state.raster;
    let indent = " ".repeat(cols.saturating_sub(raster.width) / 2);
    let mut out = String::new();
    // Save the cursor so output printed by other commands is not disturbed.
    out.push_str("\x1b7");
    if full {
        out.push_str(&format!("\x1b[{};{}r", height(raster) + 1, rows));
    }
    let lines = render(
        raster,
        state.progress,
        state.tick,
        state.step,
        state.steps.len(),
        &state.label,
        state.truecolor,
    );
    for (index, line) in lines.iter().enumerate() {
        out.push_str(&format!("\x1b[{};1H\x1b[2K{indent}{line}", index + 1));
    }
    out.push_str("\x1b8");
    out
}

fn emit(text: &str) {
    let mut stdout = io::stdout().lock();
    let _ = stdout.write_all(text.as_bytes());
    let _ = stdout.flush();
}

extern "C" fn restore_on_signal(signal: libc::c_int) {
    const RESET: &[u8] = b"\x1b[0m\x1b7\x1b[r\x1b8\x1b[?25h\n";
    // SAFETY: write and _exit are async-signal-safe.
    unsafe {
        libc::write(libc::STDOUT_FILENO, RESET.as_ptr().cast(), RESET.len());
        libc::_exit(128 + signal);
    }
}

/// Keeps the logo on screen. Dropping it restores the terminal.
pub(crate) struct Cassette {
    stop: Arc<AtomicBool>,
    ticker: Option<JoinHandle<()>>,
}

impl Cassette {
    /// Start the logo. Returns `None` when the terminal cannot show it.
    pub(crate) fn start(steps: &[&str]) -> Option<Self> {
        let (size, raster) = usable()?;
        let state = State {
            raster,
            steps: steps.iter().map(|step| step.to_string()).collect(),
            step: 0,
            label: "Getting ready".to_string(),
            progress: 0.0,
            target: 0.0,
            tick: 0,
            size,
            truecolor: truecolor_supported(),
        };

        // Clear the screen, draw the logo and park the cursor below it.
        emit("\x1b[2J");
        emit(&draw(&state, true));
        emit(&format!("\x1b[{};1H", height(&raster) + 1));
        *lock_state() = Some(state);

        // SAFETY: the handler only calls async-signal-safe functions.
        unsafe {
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
                thread::sleep(Duration::from_millis(100));
                let mut guard = lock_state();
                let Some(state) = guard.as_mut() else {
                    break;
                };
                state.tick = state.tick.wrapping_add(1);
                state.progress += (state.target - state.progress) * 0.12;
                if (state.target - state.progress).abs() < 0.003 {
                    state.progress = state.target;
                }
                let mut full = false;
                if let Some(size) = terminal_size().filter(|size| *size != state.size) {
                    state.size = size;
                    match pick(size.0, size.1) {
                        Some(raster) => state.raster = raster,
                        None => {
                            // Too small now: give the whole screen back.
                            emit("\x1b[0m\x1b7\x1b[r\x1b8");
                            *guard = None;
                            break;
                        }
                    }
                    emit("\x1b[2J");
                    full = true;
                }
                let frame = draw(state, full);
                emit(&frame);
            }
        });

        Some(Self {
            stop,
            ticker: Some(ticker),
        })
    }

    /// Fill the logo, leave it on screen and restore scrolling.
    pub(crate) fn finish(mut self) {
        {
            let mut guard = lock_state();
            if let Some(state) = guard.as_mut() {
                state.step = state.steps.len();
                state.label = "Done".to_string();
                state.target = 1.0;
            }
        }
        // Let the colour reach the end, then hold the finished logo a moment.
        for _ in 0..40 {
            thread::sleep(Duration::from_millis(100));
            let done = lock_state()
                .as_ref()
                .map_or(true, |state| state.progress >= 0.999);
            if done {
                break;
            }
        }
        thread::sleep(Duration::from_millis(700));
        self.shutdown();
    }

    fn shutdown(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(ticker) = self.ticker.take() {
            let _ = ticker.join();
        }
        if lock_state().take().is_some() {
            // Release the scroll region without moving the cursor.
            emit("\x1b7\x1b[r\x1b8");
        }
        // SAFETY: restoring the default dispositions is always sound.
        unsafe {
            libc::signal(libc::SIGINT, libc::SIG_DFL);
            libc::signal(libc::SIGTERM, libc::SIG_DFL);
        }
    }
}

impl Drop for Cassette {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Move the colour to the given install step. Does nothing when no logo is on
/// screen, so callers never need to check.
pub(crate) fn step(title: &str) {
    let mut guard = lock_state();
    let Some(state) = guard.as_mut() else {
        return;
    };
    let index = state
        .steps
        .iter()
        .position(|candidate| candidate == title)
        .unwrap_or(state.step);
    state.step = index + 1;
    state.label = title.to_string();
    // The colour covers the steps already finished.
    state.target = index as f32 / state.steps.len().max(1) as f32;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn width(line: &str) -> usize {
        // Strip ANSI sequences before counting columns.
        let mut count = 0;
        let mut chars = line.chars();
        while let Some(c) = chars.next() {
            if c == '\x1b' {
                for next in chars.by_ref() {
                    if next == 'm' {
                        break;
                    }
                }
            } else {
                count += 1;
            }
        }
        count
    }

    /// Number of cells drawn with a foreground that is not a grey.
    fn coloured_cells(lines: &[String]) -> usize {
        lines
            .iter()
            .flat_map(|line| line.split("38;2;").skip(1))
            .filter(|rest| {
                let mut parts = rest.split([';', 'm']);
                let r = parts.next().and_then(|v| v.parse::<i32>().ok());
                let g = parts.next().and_then(|v| v.parse::<i32>().ok());
                let b = parts.next().and_then(|v| v.parse::<i32>().ok());
                matches!((r, g, b), (Some(r), Some(g), Some(b)) if (r - g).abs() > 12 || (g - b).abs() > 12)
            })
            .count()
    }

    #[test]
    fn bundled_logos_load_and_have_content() {
        for raster in [large(), small()] {
            assert!(raster.rows() >= 9);
            let opaque = (0..raster.height)
                .flat_map(|y| (0..raster.width).map(move |x| (x, y)))
                .filter(|(x, y)| raster.pixel(*x, *y).opaque)
                .count();
            assert!(opaque > raster.width * raster.height / 10);
        }
    }

    #[test]
    fn every_frame_has_the_same_shape() {
        for raster in [large(), small()] {
            for progress in [0.0, 0.3, 0.7, 1.0] {
                let lines = render(&raster, progress, 3, 2, 6, "Packages", true);
                assert_eq!(lines.len(), height(&raster));
                for line in &lines[..raster.rows()] {
                    assert_eq!(width(line), raster.width);
                }
                assert!(width(&lines[raster.rows()]) <= raster.width);
            }
        }
    }

    #[test]
    fn colour_grows_with_the_percentage() {
        let raster = large();
        let count = |progress: f32| {
            coloured_cells(&render(&raster, progress, 0, 1, 6, "x", true)[..raster.rows()])
        };
        assert_eq!(count(0.0), 0);
        assert!(count(0.5) > 0);
        assert!(count(1.0) > count(0.5));
    }

    #[test]
    fn colour_starts_on_the_left() {
        let raster = large();
        let lines = render(&raster, 0.25, 0, 1, 6, "x", true);
        let first_row = &lines[raster.rows() / 2];
        let first_colour = first_row.find("38;2;").expect("some colour");
        let last_cell = first_row.rfind("38;2;").expect("some colour");
        assert!(first_colour < last_cell);
        // The right half of the logo is still grey at 25%.
        let right = render(&raster, 0.25, 0, 1, 6, "x", true)
            .iter()
            .map(|line| {
                let cells: Vec<&str> = line.split("\x1b[0").collect();
                cells[cells.len() * 3 / 4..].join("\x1b[0")
            })
            .collect::<Vec<_>>();
        assert_eq!(coloured_cells(&right), 0);
    }

    #[test]
    fn finished_logo_keeps_the_original_colours() {
        let raster = large();
        let lines = render(&raster, 1.0, 5, 6, 6, "Done", true);
        let logo = lines[..raster.rows()].join("");
        // Brand accent #9b86e8 = 155;134;232 must be present at 100%.
        assert!(logo.contains("38;2;155;134;232"));
        assert!(lines[raster.rows()].contains("100%"));
    }

    #[test]
    fn step_is_a_no_op_without_a_logo() {
        step("Packages");
        assert!(lock_state().is_none());
    }

    #[test]
    fn nearest_256_colour_is_sane() {
        assert_eq!(to_256((0, 0, 0)), 16);
        assert_eq!(to_256((255, 255, 255)), 231);
        assert_eq!(to_256((255, 0, 0)), 196);
    }

    #[test]
    fn small_terminals_get_a_smaller_logo_or_none() {
        assert_eq!(pick(30, 120).map(|r| r.width), Some(94));
        assert_eq!(pick(30, 80).map(|r| r.width), Some(70));
        assert!(pick(30, 60).is_none());
        assert!(pick(15, 120).is_none());
    }
}
