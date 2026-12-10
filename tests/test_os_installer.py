"""Tests for os/cachyos-install.sh and the way bootstrap.sh uses it.

Nothing here needs root or touches a disk: the installer is sourced (its main
is guarded) and its pure functions run in a bash subshell, or it runs with
--dry-run against fake whiptail/gum binaries.
"""

import os
import platform
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OS_SCRIPT = REPO_ROOT / "os" / "cachyos-install.sh"
BOOTSTRAP = REPO_ROOT / "bootstrap.sh"
MAKE_LOGO = REPO_ROOT / "os" / "tools" / "make-logo.py"

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# Tools the installer's UI and splash code needs, linked into a private PATH so
# the tests do not depend on (or pick up) a real gum or whiptail.
BASIC_TOOLS = [
    "bash", "cat", "grep", "sed", "tail", "tr", "stty", "mktemp", "rm", "uname",
    "sleep", "env", "dirname", "head", "sort", "wc", "awk", "date", "id", "find",
    "tput", "clear", "basename",
]


def strip_ansi(text: str) -> str:
    return ANSI.sub("", text)


def run_bash(script: str, env: dict | None = None, path: str | None = None):
    full_env = {
        "PATH": path or os.environ["PATH"],
        "HOME": os.environ.get("HOME", "/tmp"),
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
    }
    if env:
        full_env.update(env)
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, env=full_env, timeout=60
    )


def sourced(body: str, env: dict | None = None, path: str | None = None):
    """Run `body` after sourcing the installer (main does not run)."""
    return run_bash(f'source "{OS_SCRIPT}"\n{body}', env, path)


class FakeBin:
    """A private bin directory with the basic tools plus fake binaries."""

    def __init__(self, fakes: dict[str, str] | None = None):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for tool in BASIC_TOOLS:
            real = shutil.which(tool)
            if real:
                (self.dir / tool).symlink_to(real)
        for name, body in (fakes or {}).items():
            fake = self.dir / name
            fake.write_text("#!/bin/bash\n" + body)
            fake.chmod(0o755)

    def close(self):
        self.tmp.cleanup()


class SyntaxTests(unittest.TestCase):
    def test_bash_syntax(self):
        for script in (OS_SCRIPT, BOOTSTRAP):
            with self.subTest(script=script.name):
                result = subprocess.run(
                    ["bash", "-n", str(script)], capture_output=True, text=True
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_and_unknown_option(self):
        result = subprocess.run(
            ["bash", str(OS_SCRIPT), "--help"], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0)
        for flag in ("--dry-run", "CACHYOS_ROOT_FILE", "CACHYOS_NO_REBOOT", "OARPY_UI"):
            self.assertIn(flag, result.stdout)
        bad = subprocess.run(
            ["bash", str(OS_SCRIPT), "--nope"], capture_output=True, text=True
        )
        self.assertNotEqual(bad.returncode, 0)


class LogoTests(unittest.TestCase):
    def test_logo_data_shape(self):
        result = sourced('echo "$LOGO_W $LOGO_H ${#LOGO_DATA[@]}"; printf "%s\\n" "${LOGO_DATA[@]}"')
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        w, h, count = (int(v) for v in lines[0].split())
        self.assertEqual((w, h, count), (32, 32, 32))
        self.assertEqual(w % 8, 0)
        for row in lines[1:]:
            self.assertRegex(row, rf"^[0-9a-f]{{{w}}}$")
        # a real picture, not a flat placeholder
        self.assertGreater(len(set("".join(lines[1:]))), 4)

    def test_logo_rows_have_expected_width_in_every_colour_mode(self):
        for mode in ("truecolor", "256", "16", "none"):
            with self.subTest(mode=mode):
                result = sourced(
                    'detect_colour; build_word; build_palette\n'
                    'for ((i = 0; i < LOGO_H / 2; i++)); do px_row LOGO_DATA "$LOGO_W" "$i" 99; printf "%s\\n" "$PXROW"; done',
                    env={"OARPY_COLOR": mode},
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                rows = result.stdout.splitlines()
                self.assertEqual(len(rows), 16)
                for row in rows:
                    self.assertEqual(len(strip_ansi(row)), 32)

    def test_sixteen_colour_mode_uses_only_basic_codes(self):
        result = sourced(
            'detect_colour; build_word; build_palette; px_row LOGO_DATA "$LOGO_W" 8 20; printf "%s" "$PXROW"',
            env={"OARPY_COLOR": "16"},
        )
        codes = set(re.findall(r"\x1b\[([0-9;]*)m", result.stdout))
        self.assertTrue(codes)
        for code in codes:
            for part in code.split(";"):
                self.assertTrue(
                    part in {"0"} or 30 <= int(part) <= 37 or 90 <= int(part) <= 97
                    or 40 <= int(part) <= 47 or 100 <= int(part) <= 107,
                    f"unexpected SGR {part} in 16 colour mode",
                )

    def test_linux_console_forces_sixteen_colours(self):
        result = sourced(
            "detect_colour; echo $COLOR_MODE",
            env={"TERM": "linux", "COLORTERM": "truecolor"},
        )
        self.assertEqual(result.stdout.strip(), "16")
        for env, expected in (
            ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, "truecolor"),
            ({"TERM": "xterm-256color", "COLORTERM": ""}, "256"),
            ({"TERM": "dumb"}, "none"),
            ({"TERM": "xterm-256color", "NO_COLOR": "1"}, "none"),
        ):
            with self.subTest(env=env):
                got = sourced("detect_colour; echo $COLOR_MODE", env=env)
                self.assertEqual(got.stdout.strip(), expected)

    def test_wordmark_letters_line_up(self):
        result = sourced(
            'build_word; echo "$WM_W"; printf "%s\\n" "${WORD[@]}"\n'
            'for g in GL_O GL_A GL_R GL_P GL_Y; do declare -n a=$g; '
            'echo "$g ${#a[@]} ${#a[0]} ${#a[1]} ${#a[2]} ${#a[3]} ${#a[4]} ${#a[5]}"; unset -n a; done'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(int(lines[0]), 9 + 8 + 8 + 8 + 9)
        for row in lines[1:7]:
            self.assertEqual(len(row), int(lines[0]))
        for line in lines[7:]:
            name, count, *widths = line.split()
            self.assertEqual(count, "6", name)
            self.assertEqual(len(set(widths)), 1, f"{name} rows differ in width")

    def test_wordmark_reads_oarpy(self):
        # Each letter has a distinctive top row; together they spell O-A-R-P-Y.
        result = sourced(
            'build_word; for g in GL_O GL_A GL_R GL_P GL_Y; do declare -n a=$g; '
            'printf "%s|" "${a[*]}"; unset -n a; done'
        )
        glyphs = result.stdout.rstrip("|").split("|")
        self.assertEqual(len(set(glyphs)), 5, "the five letters must all differ")
        self.assertTrue(glyphs[0].startswith(" ██████╗ "))  # O
        self.assertIn("███████║", glyphs[1])  # A has a crossbar
        self.assertIn("██║     ", glyphs[3])  # P has no right leg
        self.assertTrue(glyphs[4].startswith("██╗   ██╗"))  # Y


class SplashTests(unittest.TestCase):
    def preview(self, permille, cols=80, rows=25, mode="none"):
        return subprocess.run(
            ["bash", str(OS_SCRIPT), "--splash-preview", str(permille)],
            capture_output=True, text=True,
            env={**os.environ, "OARPY_COLS": str(cols), "OARPY_ROWS": str(rows),
                 "OARPY_COLOR": mode, "LC_ALL": "C.UTF-8"},
        )

    def test_full_layout_has_logo_rows_and_fits(self):
        result = self.preview(500)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 16)
        self.assertTrue(all(len(strip_ansi(line)) <= 80 for line in lines))
        text = "\n".join(lines)
        self.assertIn("instalador de CachyOS", text)
        self.assertIn("pacstrap", text)
        self.assertIn("50%", text)

    def test_progress_bar_width_and_percent(self):
        widths = set()
        for permille, pct in ((0, 0), (250, 25), (500, 50), (1000, 100)):
            with self.subTest(permille=permille):
                result = self.preview(permille)
                bar_line = next(line for line in result.stdout.splitlines() if "%" in line)
                match = re.search(r"([█░]+) +(\d+)%", bar_line)
                self.assertIsNotNone(match, bar_line)
                cells, got = match.group(1), int(match.group(2))
                self.assertEqual(got, pct)
                widths.add(len(cells))
                self.assertEqual(cells.count("█"), permille * len(cells) // 1000)
        self.assertEqual(len(widths), 1, "the bar keeps its width")

    def test_word_only_layout_on_narrow_terminal(self):
        result = self.preview(300, cols=60, rows=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 12)

    def test_tiny_terminal_has_no_splash(self):
        result = self.preview(300, cols=40, rows=10)
        self.assertNotEqual(result.returncode, 0)

    def test_colour_frame_is_a_full_set_of_escapes(self):
        result = self.preview(400, mode="truecolor")
        self.assertIn("\x1b[38;2;", result.stdout)
        self.assertEqual(len(strip_ansi(result.stdout.splitlines()[0])) <= 80, True)

    def test_phase_weights_add_up_and_progress_follows_the_phase(self):
        script = (
            'total=0; for p in "${SPLASH_PHASES[@]}"; do r=${p#*|}; total=$((total + ${r%%|*})); done; echo "total=$total"\n'
            'SPLASH_STATE=$(mktemp); LOG=$(mktemp)\n'
            'printf "S\\t1000\\tPreparando la ISO live\\nS\\t2000\\tpacstrap (descarga)\\nS\\t2500\\tsubpaso sin fase\\n" >"$SPLASH_STATE"\n'
            'splash_read_state; echo "idx=$SP_IDX title=$SP_TITLE start=$SP_PH_START"\n'
            'NOW_MS=2000; SP_PM_MAX=0; splash_progress; echo "pm_start=$SP_PM"\n'
            'NOW_MS=60000; splash_progress; echo "pm_later=$SP_PM"\n'
            'SP_INST_N=100; SP_INST_M=200; splash_progress; echo "pm_pacman=$SP_PM"\n'
            'printf "D\\n" >>"$SPLASH_STATE"; splash_read_state; splash_progress; echo "pm_done=$SP_PM"\n'
            'rm -f "$SPLASH_STATE" "$LOG"'
        )
        result = sourced(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("total=100", out)
        self.assertIn("idx=3", out)
        self.assertIn("pm_start=170", out)  # 6+6+5 weight done, none of pacstrap yet
        later = int(re.search(r"pm_later=(\d+)", out).group(1))
        pacman = int(re.search(r"pm_pacman=(\d+)", out).group(1))
        self.assertTrue(170 < later < 690, later)
        self.assertGreaterEqual(pacman, later)  # never goes backwards
        self.assertIn("pm_done=1000", out)

    def test_splash_is_disabled_without_a_terminal_or_with_plain_flags(self):
        for env in ({"OARPY_PLAIN": "1"}, {"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with self.subTest(env=env):
                result = sourced("splash_enabled && echo ON || echo OFF", env=env)
                self.assertEqual(result.stdout.strip(), "OFF")
        # dry runs and verbose runs never draw it either
        for flag in ("DRYRUN=1", "VERBOSE=1"):
            with self.subTest(flag=flag):
                result = sourced(f"{flag}; splash_enabled && echo ON || echo OFF")
                self.assertEqual(result.stdout.strip(), "OFF")


class BackendTests(unittest.TestCase):
    def pick(self, fakes, env=None):
        fake = FakeBin(fakes)
        self.addCleanup(fake.close)
        return sourced(
            'DRYRUN=1; pick_backend; echo "backend=$UI_BACKEND"',
            env=env,
            path=str(fake.dir),
        )

    def test_gum_is_preferred(self):
        result = self.pick({"gum": "exit 0\n", "whiptail": "exit 0\n"})
        self.assertIn("backend=gum", result.stdout)

    def test_whiptail_when_gum_is_missing(self):
        result = self.pick({"whiptail": "exit 0\n", "dialog": "exit 0\n"})
        self.assertIn("backend=whiptail", result.stdout)

    def test_dialog_as_last_resort(self):
        result = self.pick({"dialog": "exit 0\n"})
        self.assertIn("backend=dialog", result.stdout)

    def test_forced_backend(self):
        result = self.pick(
            {"gum": "exit 0\n", "whiptail": "exit 0\n", "dialog": "exit 0\n"},
            env={"OARPY_UI": "dialog"},
        )
        self.assertIn("backend=dialog", result.stdout)
        result = self.pick({"gum": "exit 0\n", "whiptail": "exit 0\n"}, env={"OARPY_UI": "whiptail"})
        self.assertIn("backend=whiptail", result.stdout)

    def test_no_backend_is_an_error(self):
        result = self.pick({})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No hay gum, whiptail ni dialog", result.stderr)

    def test_dry_run_never_installs_gum(self):
        # pacman would be the way to install gum; a dry run must not call it.
        marker = tempfile.NamedTemporaryFile(delete=False)
        marker.close()
        self.addCleanup(os.unlink, marker.name)
        result = self.pick(
            {"pacman": f"echo called >>{marker.name}\nexit 0\n", "whiptail": "exit 0\n"}
        )
        self.assertIn("backend=whiptail", result.stdout)
        self.assertEqual(Path(marker.name).read_text(), "")


class GumContractTests(unittest.TestCase):
    """The gum backend keeps the contracts of the whiptail one."""

    FAKE_GUM = r"""
case $1 in
  choose)
    if [[ " $* " == *" --no-limit "* ]]; then
      n=$#; printf '%s\n' "${@: -2}"
    else
      printf '%s\n' "${@: -1}"
    fi ;;
  confirm) exit "${FAKE_CONFIRM:-0}" ;;
  input) echo "typed value" ;;
  style) printf '%s\n' "${@: -1}" ;;
  *) exit 0 ;;
esac
exit "${FAKE_RC:-0}"
"""

    def run_ui(self, body, env=None):
        fake = FakeBin({"gum": self.FAKE_GUM, "whiptail": "exit 0\n"})
        self.addCleanup(fake.close)
        return sourced(
            f'DRYRUN=1; pick_backend; term_size() {{ ROWS=30; COLS=100; LINES_=30; COLS_=100; W=80; }}\n{body}',
            env=env,
            path=str(fake.dir),
        )

    def test_menu_returns_the_tag_of_the_choice(self):
        result = self.run_ui(
            'out=$(ui_menu "T" "texto" "" a "Alfa, uno" b "Beta" 2>/dev/null); echo "tag=$out"'
        )
        self.assertIn("tag=b", result.stdout)

    def test_checklist_returns_one_tag_per_line(self):
        result = self.run_ui(
            'ui_checklist "T" "texto" a "Alfa, uno" on b "Beta" off c "Gamma" on 2>/dev/null'
        )
        self.assertEqual(result.stdout.split(), ["b", "c"])

    def test_cancel_is_a_nonzero_exit(self):
        result = self.run_ui(
            'ui_menu "T" "x" "" a "Alfa" 2>/dev/null >/dev/null; echo "rc=$?"',
            env={"FAKE_RC": "130"},
        )
        self.assertIn("rc=1", result.stdout)

    def test_yesno_input_and_pass(self):
        result = self.run_ui(
            'ui_yesno "T" "x" 2>/dev/null; echo "yes=$?"\n'
            'FAKE_CONFIRM=1 ui_yesno "T" "x" defaultno 2>/dev/null; echo "no=$?"\n'
            'echo "in=$(ui_input T x def 2>/dev/null)"\n'
            'echo "pw=$(ui_pass T x 2>/dev/null)"'
        )
        for expected in ("yes=0", "no=1", "in=typed value", "pw=typed value"):
            self.assertIn(expected, result.stdout)


class HubTests(unittest.TestCase):
    STUBS = r"""
DRYRUN=1; UEFI=1; EXTRAS=(sudo); REPO_LEVEL=v3
CALLS=$(mktemp); MENU=$(mktemp)
printf '%s\n' install quit >"$MENU"
ui_menu() {
  local next; next=$(head -n1 "$MENU"); sed -i 1d "$MENU"; printf '%s\n' "${next:-quit}"
}
ui_msg() { printf 'MSG %s | %s\n' "$1" "$2" >>"$CALLS"; }
confirm_quit() { return 0; }
run_install_flow() { echo INSTALL >>"$CALLS"; exit 0; }
set_crumb() { :; }
trap 'cat "$CALLS"' EXIT
"""

    def hub(self, extra):
        return sourced(self.STUBS + extra + "\nhub")

    def test_install_is_refused_while_the_plan_is_invalid(self):
        result = self.hub(
            'validate_plan() { echo "Falta la partición raíz (/)."; return 1; }; USERNAME=u; USER_PASS=p'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Todavía no se puede instalar", result.stdout)
        self.assertIn("Falta la partición raíz", result.stdout)
        self.assertNotIn("INSTALL", result.stdout)

    def test_install_needs_a_user_too(self):
        result = self.hub('validate_plan() { return 0; }')
        self.assertIn("Falta crear el usuario", result.stdout)
        self.assertNotIn("INSTALL", result.stdout)

    def test_install_runs_when_everything_is_valid(self):
        result = self.hub('validate_plan() { return 0; }; USERNAME=u; USER_PASS=p')
        self.assertIn("INSTALL", result.stdout)
        self.assertNotIn("Todavía no se puede instalar", result.stdout)

    def test_warnings_do_not_block(self):
        result = self.hub(
            'validate_plan() { echo "AVISO: algo menor"; return 0; }; USERNAME=u; USER_PASS=p'
        )
        self.assertIn("INSTALL", result.stdout)

    def test_bios_needs_the_grub_disk(self):
        result = self.hub(
            'UEFI=0; validate_plan() { return 0; }; root_dev() { echo /dev/sda1; }; USERNAME=u; USER_PASS=p'
        )
        self.assertIn("disco de GRUB", result.stdout)
        self.assertNotIn("INSTALL", result.stdout)

    def test_sections_are_listed_with_their_values(self):
        result = sourced(
            'DRYRUN=1; EXTRAS=(sudo nano); USERNAME=ana; ROOT_PASS=""; REPO_LEVEL=v3\n'
            'val_users; echo; val_system; echo; val_extras; echo; val_disks; echo'
        )
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "ana (root bloqueado)")
        self.assertIn("linux-cachyos · v3", lines[1])
        self.assertEqual(lines[2], "sudo nano")
        self.assertEqual(lines[3], "sin configurar")


class StateSafetyTests(unittest.TestCase):
    """Cancelling (Esc) inside a section must not blank the state, and BIOS needs GRUB."""

    # ui_* stubs: answers come from FAKE_ANSWERS (one per call, then failure)
    STUBS = r"""
DRYRUN=1; UEFI=1
ANS=$(mktemp); printf '%s\n' $FAKE_ANSWERS >"$ANS"
pop() { local n; n=$(head -n1 "$ANS"); sed -i 1d "$ANS"; [[ -n $n && $n != FAIL ]] && { printf '%s\n' "$n"; return 0; }; return 1; }
ui_menu() { pop; }
ui_input() { pop; }
ui_pass() { pop; }
ui_checklist() { pop; }
ui_msg() { echo "MSG $1" >&2; }
ui_yesno() { return 1; }
"""

    def run_steps(self, answers, body):
        return sourced(self.STUBS + body, env={"FAKE_ANSWERS": answers})

    def test_bios_without_visiting_system_still_uses_grub(self):
        result = sourced('UEFI=0; BOOTLOADER=systemd-boot; normalize_state; echo $BOOTLOADER')
        self.assertEqual(result.stdout.strip(), "grub")
        result = sourced('UEFI=1; BOOTLOADER=systemd-boot; normalize_state; echo $BOOTLOADER')
        self.assertEqual(result.stdout.strip(), "systemd-boot")

    def test_hub_problems_rejects_systemd_boot_on_bios(self):
        result = sourced(
            'DRYRUN=1; UEFI=0; BOOTLOADER=systemd-boot; USERNAME=u; USER_PASS=p; BIOS_DISK=/dev/x\n'
            'validate_plan() { return 0; }; bios_disk_problem() { return 1; }\n'
            'hub_problems; echo "rc=$?"'
        )
        self.assertIn("solo se puede usar GRUB", result.stdout)
        self.assertIn("rc=1", result.stdout)

    def test_hub_normalises_the_bootloader_before_installing(self):
        result = sourced(
            HubTests.STUBS + 'UEFI=0; BOOTLOADER=systemd-boot; trap \'echo "boot=$BOOTLOADER"; cat "$CALLS"\' EXIT\n'
            'validate_plan() { return 0; }; USERNAME=u; USER_PASS=p; BIOS_DISK=/dev/x; bios_disk_problem() { return 1; }\n'
            'root_dev() { echo /dev/x1; }\nhub'
        )
        self.assertIn("boot=grub", result.stdout)
        self.assertIn("INSTALL", result.stdout)

    def test_cancel_in_system_keeps_everything(self):
        result = self.run_steps(
            "linux-lts v3",  # kernel and repo answered, bootloader cancelled
            'UEFI=1; KERNEL=linux-cachyos; REPO_LEVEL=znver4; BOOTLOADER=grub\n'
            'step_system; echo "rc=$? $KERNEL $REPO_LEVEL $BOOTLOADER"',
        )
        self.assertIn("rc=1 linux-cachyos znver4 grub", result.stdout)

    def test_cancel_in_users_keeps_the_previous_user(self):
        result = self.run_steps(
            "bob",  # name typed, password prompt cancelled
            'USERNAME=ana; USER_PASS=old; ROOT_PASS=""\nstep_users; echo "rc=$? $USERNAME $USER_PASS"',
        )
        self.assertIn("rc=1 ana old", result.stdout)

    def test_cancel_in_locale_keeps_the_previous_values(self):
        result = self.run_steps(
            "UTC en_US.UTF-8 us",  # zone, locales, keymap; hostname cancelled
            'TZ_SEL=America/Lima; LOCALES=(es_AR.UTF-8); LANG_SEL=es_AR.UTF-8; KEYMAP=es; HOST_SEL=box\n'
            'step_locale; echo "rc=$? $TZ_SEL ${LOCALES[*]} $LANG_SEL $KEYMAP $HOST_SEL"',
        )
        self.assertIn("rc=1 America/Lima es_AR.UTF-8 es_AR.UTF-8 es box", result.stdout)

    def test_hub_problems_flags_empty_settings(self):
        result = sourced(
            'DRYRUN=1; UEFI=1; USERNAME=u; USER_PASS=p; validate_plan() { return 0; }\n'
            'KERNEL=""; hub_problems; echo "rc=$?"'
        )
        self.assertIn("kernel", result.stdout)
        self.assertIn("rc=1", result.stdout)
        result = sourced(
            'DRYRUN=1; UEFI=1; USERNAME=u; USER_PASS=p; validate_plan() { return 0; }\n'
            'HOST_SEL=""; hub_problems; echo "rc=$?"'
        )
        self.assertIn("nombre del equipo", result.stdout)

    def test_bios_disk_is_only_set_when_it_passes_the_gpt_check(self):
        body = r"""
UEFI=0; BIOS_DISK=""
list_disks() { echo /dev/sdz; }; human() { echo 1G; }; disk_kind() { echo SSD; }; disk_model() { echo m; }
root_dev() { echo /dev/sdz1; }
lsblk() { case $* in *PTTYPE*) echo gpt ;; *PARTTYPE*) echo 0fc63daf-8483-4772-8e79-3d69d8477de4 ;; esac; }
step_bios_disk; echo "rc=$? disk=[$BIOS_DISK]"
bios_disk_problem /dev/sdz && echo PROBLEM
BIOS_DISK=/dev/sdz; hub_problems_bios() { :; }
validate_plan() { return 0; }; USERNAME=u; USER_PASS=p; BOOTLOADER=grub
hub_problems; echo "hub rc=$?"
"""
        result = self.run_steps("/dev/sdz", body)
        self.assertIn("rc=1 disk=[]", result.stdout)
        self.assertIn("PROBLEM", result.stdout)
        self.assertIn("BIOS boot", result.stdout)
        self.assertIn("hub rc=1", result.stdout)

    def test_changing_the_root_clears_the_grub_disk(self):
        result = sourced(
            'P_MP[/dev/a1]=/; P_FS[/dev/a1]=ext4; P_FMT[/dev/a1]=1; BIOS_DISK=/dev/a; unassign /dev/a1; echo "[$BIOS_DISK]"'
        )
        self.assertEqual(result.stdout.strip(), "[]")

    def test_unchecking_networkmanager_warns_without_errors(self):
        result = self.run_steps(
            "sudo",
            'EXTRAS=(networkmanager sudo); step_extras; echo "rc=$? ${EXTRAS[*]}"',
        )
        self.assertIn("MSG Sin red", result.stderr)
        self.assertNotIn("command not found", result.stderr)
        self.assertIn("rc=0 sudo", result.stdout)

    def test_confirm_mentions_grub_on_bios(self):
        result = sourced(
            'UEFI=0; BIOS_DISK=/dev/vda; ui_msg() { echo "$2"; }; ui_input() { echo INSTALAR; }\nconfirm_install; echo "rc=$?"'
        )
        self.assertIn("GRUB se escribirá en el sector de arranque de /dev/vda", result.stdout)


class InterfaceTests(unittest.TestCase):
    """CACHYOS_ROOT_FILE / CACHYOS_NO_REBOOT, the way bootstrap.sh drives the script."""

    BODY = r"""
DRYRUN=0; P_MP[/dev/vda2]=/; P_FS[/dev/vda2]=ext4; P_FMT[/dev/vda2]=1
confirm_install() { return 0; }
do_install() { return "${FAKE_INSTALL_RC:-0}"; }
ui_msg() { echo "MSG $1"; }
ui_yesno() { echo "ASKED $1"; return 1; }
ui_textbox() { echo "TEXTBOX"; }
reboot() { echo REBOOT; }
LOG=$(mktemp)
run_install_flow
"""

    def flow(self, env, rc="0"):
        with tempfile.TemporaryDirectory() as tmp:
            root_file = Path(tmp) / "root-device"
            full = {"CACHYOS_ROOT_FILE": str(root_file), "FAKE_INSTALL_RC": rc, **env}
            result = sourced(self.BODY, env=full)
            written = root_file.read_text() if root_file.exists() else None
        return result, written

    def test_no_reboot_writes_the_root_device_and_does_not_ask(self):
        result, written = self.flow({"CACHYOS_NO_REBOOT": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(written.strip(), "/dev/vda2")
        self.assertIn("MSG Instalación completa", result.stdout)
        self.assertNotIn("ASKED", result.stdout)
        self.assertNotIn("REBOOT", result.stdout)

    def test_without_no_reboot_it_offers_to_reboot(self):
        result, written = self.flow({})
        self.assertEqual(written.strip(), "/dev/vda2")
        self.assertIn("ASKED Instalación completa", result.stdout)

    def test_failure_reports_no_root_device(self):
        result, written = self.flow({"CACHYOS_NO_REBOOT": "1"}, rc="1")
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(written)
        self.assertIn("MSG La instalación falló", result.stdout)

    def test_skip_net_check_is_read(self):
        result = sourced("echo $SKIP_NET_CHECK", env={"CACHYOS_SKIP_NET_CHECK": "1"})
        self.assertEqual(result.stdout.strip(), "1")


class DryRunFlowTests(unittest.TestCase):
    @unittest.skipUnless(platform.machine() == "x86_64", "the installer is x86_64 only")
    def test_dry_run_hub_and_quit(self):
        fake = FakeBin(
            {
                "whiptail": r"""
for a in "$@"; do
  case $a in --menu) echo quit >&2; exit 0 ;; esac
done
exit 0
"""
            }
        )
        self.addCleanup(fake.close)
        result = subprocess.run(
            ["bash", str(OS_SCRIPT), "--dry-run"],
            capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
            env={"PATH": str(fake.dir), "HOME": "/tmp", "LC_ALL": "C.UTF-8", "OARPY_UI": "whiptail", "TERM": "xterm"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class BootstrapTests(unittest.TestCase):
    def choice(self, bootstrap: Path, env: dict | None = None):
        result = run_bash(f'source "{bootstrap}"; os_script_choice', env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_checkout_uses_the_local_script(self):
        self.assertEqual(self.choice(BOOTSTRAP), f"local {OS_SCRIPT}")

    def test_without_a_checkout_the_script_of_the_repo_is_downloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            lone = Path(tmp) / "bootstrap.sh"
            shutil.copy(BOOTSTRAP, lone)
            self.assertEqual(
                self.choice(lone),
                "url https://raw.githubusercontent.com/oarpy/mixtap3/trunk/os/cachyos-install.sh",
            )
            self.assertEqual(
                self.choice(lone, {"MIXTAP3_REF": "v9.9.9"}),
                "url https://raw.githubusercontent.com/oarpy/mixtap3/v9.9.9/os/cachyos-install.sh",
            )

    def test_custom_url_wins_and_gist_pages_become_raw_urls(self):
        self.assertEqual(
            self.choice(BOOTSTRAP, {"MIXTAP3_OS_SCRIPT_URL": "https://example.org/x.sh"}),
            "url https://example.org/x.sh",
        )
        self.assertEqual(
            self.choice(BOOTSTRAP, {"MIXTAP3_OS_SCRIPT_URL": "https://gist.github.com/me/abc123"}),
            "url https://gist.githubusercontent.com/me/abc123/raw",
        )

    def test_fork_repo_url_selects_its_own_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            lone = Path(tmp) / "bootstrap.sh"
            shutil.copy(BOOTSTRAP, lone)
            for url, repo in (
                ("https://github.com/someone/mixtap3-fork.git", "someone/mixtap3-fork"),
                ("git@github.com:other/thing", "other/thing"),
                ("https://example.org/not/github.git", "oarpy/mixtap3"),
                ("https://github.com/bad repo/x", "oarpy/mixtap3"),
            ):
                with self.subTest(url=url):
                    self.assertEqual(
                        self.choice(lone, {"MIXTAP3_REPO_URL": url, "MIXTAP3_REF": "dev"}),
                        f"url https://raw.githubusercontent.com/{repo}/dev/os/cachyos-install.sh",
                    )

    def test_pinned_gist_logic_is_gone(self):
        text = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertNotIn("DEFAULT_OS_SCRIPT_SHA256", text)
        self.assertNotIn("gist.githubusercontent.com/oarpy", text)

    def test_the_interface_between_bootstrap_and_script_matches(self):
        bootstrap = BOOTSTRAP.read_text(encoding="utf-8")
        script = OS_SCRIPT.read_text(encoding="utf-8")
        for name in ("CACHYOS_NO_REBOOT", "CACHYOS_ROOT_FILE", "CACHYOS_SKIP_NET_CHECK"):
            self.assertIn(name, bootstrap)
            self.assertIn(name, script)
        has = run_bash(f'source "{BOOTSTRAP}"; os_script_has_interface "{OS_SCRIPT}" && echo yes')
        self.assertEqual(has.stdout.strip(), "yes")


@unittest.skipUnless(MAKE_LOGO.exists(), "make-logo.py missing")
class MakeLogoTests(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover
            self.skipTest("Pillow is not installed")
        self.Image = Image

    def test_patch_replaces_the_logo_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "gradient.png"
            img = self.Image.new("L", (64, 64))
            img.putdata([(x * 4) % 256 for y in range(64) for x in range(64)])
            img.save(image)
            target = Path(tmp) / "installer.sh"
            shutil.copy(OS_SCRIPT, target)
            result = subprocess.run(
                ["python3", "-I", str(MAKE_LOGO), str(image), "--size", "16", "--patch", str(target)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = target.read_text(encoding="utf-8")
            self.assertIn("LOGO_W=16", text)
            self.assertIn("LOGO_H=16", text)
            self.assertEqual(text.count("oarpy-logo:begin"), 1)
            rows = re.findall(r'^  "([0-9a-f]+)"$', text.split("oarpy-logo:begin")[1].split("oarpy-logo:end")[0], re.M)
            self.assertEqual(len(rows), 16)
            self.assertTrue(all(len(r) == 16 for r in rows))
            check = subprocess.run(["bash", "-n", str(target)], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == "__main__":
    unittest.main()
