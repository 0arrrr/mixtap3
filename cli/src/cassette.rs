//! Animated cassette shown at the top of the terminal during `mixtap3 install`.
//!
//! The cassette is pinned to the first rows of the screen with an ANSI scroll
//! region, so the installer output keeps scrolling underneath it. The tape
//! moves from the left reel to the right reel as the install steps complete,
//! and a background thread keeps the reels turning while long commands run.
//!
//! Nothing is drawn unless stdout is a terminal that is large enough, `TERM`
//! is not `dumb`, and `MIXTAP3_PLAIN` is unset. In every other case the
//! installer prints exactly what it printed before.

use std::io::{self, IsTerminal, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

/// Rows used by the cassette, including the status line and a blank row.
const HEIGHT: usize = 11;
/// Width of the drawn cassette in terminal columns.
const WIDTH: usize = 44;
const MIN_ROWS: usize = 24;
const MIN_COLS: usize = WIDTH + 4;
const SPOKES: [char; 4] = ['|', '/', '-', '\\'];

struct State {
    steps: Vec<String>,
    step: usize,
    label: String,
    progress: f32,
    target: f32,
    tick: usize,
    size: (usize, usize),
    color: bool,
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

fn lock_state() -> std::sync::MutexGuard<'static, Option<State>> {
    STATE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Pure frame renderer, kept apart from the terminal so it can be tested.
///
/// Returns exactly [`HEIGHT`] lines. Each one is padded to the same width.
pub(crate) fn render(
    progress: f32,
    tick: usize,
    step: usize,
    total: usize,
    label: &str,
    color: bool,
) -> Vec<String> {
    let progress = progress.clamp(0.0, 1.0);
    let accent = |text: &str| paint(color, "38;5;141", text);
    let dim = |text: &str| paint(color, "2", text);
    let bold = |text: &str| paint(color, "1;38;5;183", text);

    let inner = WIDTH - 2;
    let rule = "─".repeat(inner);
    let spoke = SPOKES[tick % SPOKES.len()];
    // Spokes of the right reel turn the other way, as on a real deck.
    let spoke_right = SPOKES[(SPOKES.len() - tick % SPOKES.len()) % SPOKES.len()];

    let radius = |fraction: f32| 1 + (fraction.clamp(0.0, 1.0) * 2.0).round() as usize;
    let left = reel(radius(1.0 - progress), spoke);
    let right = reel(radius(progress), spoke_right);

    let bar_width = 14;
    let filled = (progress * bar_width as f32).round() as usize;
    let tape = format!(
        "{}{}",
        "█".repeat(filled.min(bar_width)),
        "░".repeat(bar_width - filled.min(bar_width))
    );

    let mut lines = Vec::with_capacity(HEIGHT);
    lines.push(accent(&format!("╭{rule}╮")));
    lines.push(format!(
        "{}{}{}",
        accent("│"),
        accent(&format!(" ╭{}╮ ", "─".repeat(inner - 4))),
        accent("│")
    ));
    let title = format!("  M I X T A P 3{}", " ".repeat(inner - 4 - 15 - 16));
    lines.push(format!(
        "{}{}{}{}{}",
        accent("│"),
        accent(" │"),
        bold(&title) + &dim("side A · 90 min "),
        accent("│ "),
        accent("│")
    ));
    lines.push(format!(
        "{}{}{}",
        accent("│"),
        accent(&format!(" ╰{}╯ ", "─".repeat(inner - 4))),
        accent("│")
    ));
    let window_inner = inner - 8;
    lines.push(format!(
        "{}{}{}",
        accent("│"),
        accent(&format!("    ╭{}╮    ", "─".repeat(window_inner - 2))),
        accent("│")
    ));
    lines.push(format!(
        "{}{}{}{}{}",
        accent("│"),
        accent("    │"),
        format!(" {left} {tape} {right} ")
            .replace('█', &accent("█"))
            .replace('░', &dim("░")),
        accent("│    "),
        accent("│")
    ));
    lines.push(format!(
        "{}{}{}",
        accent("│"),
        accent(&format!("    ╰{}╯    ", "─".repeat(window_inner - 2))),
        accent("│")
    ));
    let trapezoid = format!("/{}\\", "_".repeat(inner - 14));
    lines.push(format!(
        "{}{}{}",
        accent("│"),
        dim(&format!("      {trapezoid}      ")),
        accent("│")
    ));
    lines.push(accent(&format!("╰{rule}╯")));

    let percent = (progress * 100.0).round() as usize;
    let status = if total == 0 {
        label.to_string()
    } else {
        format!("{label} · {step}/{total}")
    };
    let mut status: String = status.chars().take(WIDTH - 8).collect();
    let padding = (WIDTH - 6).saturating_sub(status.chars().count());
    status.push_str(&" ".repeat(padding));
    lines.push(format!(
        "{} {}{}",
        accent("▸"),
        status,
        dim(&format!("{percent:>3}%"))
    ));
    lines.push(String::new());

    debug_assert_eq!(lines.len(), HEIGHT);
    lines
}

fn reel(radius: usize, spoke: char) -> String {
    let radius = radius.clamp(1, 3);
    let tape = "▒".repeat(radius - 1);
    let body = format!("({tape}{spoke}{tape})");
    let width = 2 * radius + 1;
    let pad = (7 - width) / 2;
    format!("{}{}{}", " ".repeat(pad), body, " ".repeat(7 - width - pad))
}

fn paint(color: bool, code: &str, text: &str) -> String {
    if color {
        format!("\x1b[{code}m{text}\x1b[0m")
    } else {
        text.to_string()
    }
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

fn usable() -> Option<(usize, usize)> {
    if !io::stdout().is_terminal() || std::env::var_os("MIXTAP3_PLAIN").is_some() {
        return None;
    }
    if std::env::var("TERM")
        .map(|term| term == "dumb")
        .unwrap_or(false)
    {
        return None;
    }
    terminal_size().filter(|(rows, cols)| *rows >= MIN_ROWS && *cols >= MIN_COLS)
}

fn draw(state: &State, full: bool) -> String {
    let (rows, cols) = state.size;
    let indent = " ".repeat(cols.saturating_sub(WIDTH) / 2);
    let mut out = String::new();
    // Save the cursor so output printed by other commands is not disturbed.
    out.push_str("\x1b7");
    if full {
        out.push_str(&format!("\x1b[{};{}r", HEIGHT + 1, rows));
    }
    let lines = render(
        state.progress,
        state.tick,
        state.step,
        state.steps.len(),
        &state.label,
        state.color,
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
    const RESET: &[u8] = b"\x1b7\x1b[r\x1b8\x1b[?25h\n";
    // SAFETY: write and _exit are async-signal-safe.
    unsafe {
        libc::write(libc::STDOUT_FILENO, RESET.as_ptr().cast(), RESET.len());
        libc::_exit(128 + signal);
    }
}

/// Keeps the cassette on screen. Dropping it restores the terminal.
pub(crate) struct Cassette {
    stop: Arc<AtomicBool>,
    ticker: Option<JoinHandle<()>>,
}

impl Cassette {
    /// Start the cassette. Returns `None` when the terminal cannot show it.
    pub(crate) fn start(steps: &[&str]) -> Option<Self> {
        let size = usable()?;
        let color = std::env::var_os("NO_COLOR").is_none();
        let state = State {
            steps: steps.iter().map(|step| step.to_string()).collect(),
            step: 0,
            label: "Getting ready".to_string(),
            progress: 0.0,
            target: 0.0,
            tick: 0,
            size,
            color,
        };

        // Clear the screen, draw the cassette and park the cursor below it.
        emit("\x1b[2J");
        emit(&draw(&state, true));
        emit(&format!("\x1b[{};1H", HEIGHT + 1));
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
                thread::sleep(Duration::from_millis(110));
                let mut guard = lock_state();
                let Some(state) = guard.as_mut() else {
                    break;
                };
                state.tick = state.tick.wrapping_add(1);
                state.progress += (state.target - state.progress) * 0.18;
                if (state.target - state.progress).abs() < 0.004 {
                    state.progress = state.target;
                }
                let resized = terminal_size().filter(|size| *size != state.size);
                if let Some(size) = resized {
                    state.size = size;
                    emit("\x1b[2J");
                }
                let frame = draw(state, resized.is_some());
                emit(&frame);
            }
        });

        Some(Self {
            stop,
            ticker: Some(ticker),
        })
    }

    /// Fill the tape, leave the cassette on screen and restore scrolling.
    pub(crate) fn finish(mut self) {
        {
            let mut guard = lock_state();
            if let Some(state) = guard.as_mut() {
                state.step = state.steps.len();
                state.label = "Done".to_string();
                state.target = 1.0;
            }
        }
        // Let the tape reach the end, then hold the full cassette for a moment.
        for _ in 0..30 {
            thread::sleep(Duration::from_millis(100));
            let done = lock_state()
                .as_ref()
                .map_or(true, |state| state.progress >= 0.999);
            if done {
                break;
            }
        }
        thread::sleep(Duration::from_millis(500));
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

/// Move the tape to the given install step. Does nothing when no cassette is
/// on screen, so callers never need to check.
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
    // The tape position counts the steps already finished.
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

    #[test]
    fn every_frame_has_the_same_shape() {
        for progress in [0.0, 0.2, 0.5, 0.8, 1.0] {
            for tick in 0..4 {
                let lines = render(progress, tick, 2, 6, "Packages", false);
                assert_eq!(lines.len(), HEIGHT);
                for line in &lines[..9] {
                    assert_eq!(width(line), WIDTH, "{line:?}");
                }
                assert!(width(&lines[9]) <= WIDTH);
            }
        }
    }

    #[test]
    fn tape_moves_from_left_reel_to_right_reel() {
        let start = render(0.0, 0, 0, 6, "Start", false);
        let end = render(1.0, 0, 6, 6, "Done", false);
        assert!(start[5].contains("(▒▒|▒▒)"));
        assert!(end[5].contains("(▒▒|▒▒)"));
        assert!(start[5].find("(▒▒|▒▒)") < start[5].find("(|)").or(Some(usize::MAX)));
        assert!(end[5].find("(|)") < end[5].find("(▒▒|▒▒)"));
        assert!(start[5].contains("░░░░░░░░░░░░░░"));
        assert!(end[5].contains("██████████████"));
    }

    #[test]
    fn colour_can_be_turned_off() {
        let lines = render(0.5, 1, 3, 6, "Dotfiles", false);
        assert!(lines.iter().all(|line| !line.contains('\x1b')));
        assert!(lines[9].contains("Dotfiles · 3/6"));
        assert!(lines[9].contains(" 50%"));
    }

    #[test]
    fn step_is_a_no_op_without_a_cassette() {
        step("Packages");
        assert!(lock_state().is_none());
    }
}
