import builtins
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("moza_setup", Path(__file__).resolve().parents[1] / "backend/setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def test_clean_machine_reports_packages_rules_and_architecture(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(setup, "ROOT", Path(directory)), patch.object(setup, "RULE_DIRS", [Path(directory)]), patch.object(setup.importlib, "import_module", side_effect=ImportError):
                state = setup.probe()
        self.assertEqual(set(state["packages"]), set(setup.PACKAGES.values()) | {"gtk4", "libadwaita"})
        self.assertTrue(state["rules"])
        self.assertTrue(state["binary"])

    def test_existing_rules_and_dependencies_need_no_install(self):
        state = dict(packages=[], rules=False, binary=False)
        with patch.object(setup, "probe", return_value=state), patch.object(setup.subprocess, "run") as run:
            setup.install()
        run.assert_not_called()

    def test_installer_uses_only_missing_packages_and_preserves_rules(self):
        state = dict(packages=["python-yaml"], rules=True, binary=False)
        with tempfile.TemporaryDirectory() as directory, patch.object(setup, "RULE_DIRS", [Path(directory)]), \
                patch.object(setup, "probe", return_value=state), patch.object(setup.subprocess, "run") as run:
            setup.install()
        self.assertEqual(run.call_args_list[0].args[0], ["omarchy", "pkg", "add", "python-yaml"])
        self.assertEqual(run.call_args_list[1].args[0], ["sudo", "cp", "--update=none", "--no-preserve=mode",
                         "/dev/stdin", str(Path(directory) / "70-omarchy-moza.rules")])
        self.assertEqual(run.call_args_list[1].kwargs["input"], setup.SEAT_RULES.encode())
        self.assertEqual(run.call_count, 3)

    def test_shipped_rules_grant_the_seat_user_and_never_every_user(self):
        seat = setup.SEAT_RULES
        rules = [line for line in seat.splitlines() if line and not line.startswith("#")]
        self.assertTrue(rules)
        self.assertTrue(all('TAG+="uaccess"' in line and "MODE" not in line for line in rules))
        self.assertIn('ATTRS{idVendor}=="346e"', seat)
        # systemd applies uaccess in 73-seat-late.rules; later files are too late.
        self.assertLess(setup.RULES, "73-seat-late.rules")
        for text in (seat, setup.BOXFLAT_OVERRIDE):
            self.assertFalse(setup.every_user_can_write(text), text)
        self.assertTrue(setup.world_writable(setup.ROOT / "vendor/boxflat/udev/99-boxflat.rules"))

    def test_world_writable_boxflat_rule_is_replaced_on_existing_installs(self):
        old = (setup.ROOT / "vendor/boxflat/udev/99-boxflat.rules").read_text()
        with tempfile.TemporaryDirectory() as etc, tempfile.TemporaryDirectory() as lib:
            dirs = [Path(etc), Path(lib)]
            (dirs[0] / "70-omarchy-moza.rules").write_text("")
            with patch.object(setup, "RULE_DIRS", dirs), patch.object(setup.importlib, "import_module"):
                self.assertFalse(setup.probe()["rules"])
                # A package's world-writable rule in /usr/lib needs an override in /etc.
                (dirs[1] / "99-boxflat.rules").write_text(old)
                self.assertTrue(setup.probe()["rules"])
                # The rule an earlier version installed in /etc.
                (dirs[0] / "99-boxflat.rules").write_text(old)
                state = setup.probe()
                self.assertTrue(state["rules"])
                with patch.object(setup, "probe", return_value=dict(state, binary=False)), \
                        patch.object(setup.subprocess, "run", return_value=Mock(returncode=0)) as run, \
                        patch.object(builtins, "input", return_value="yes"):
                    setup.install()
                override = next(c for c in run.call_args_list if setup.OVERRIDE in c.args[0])
                self.assertEqual(override.args[0][:6], ["sudo", "/usr/bin/python3", "-I", "-c", setup.OVERRIDE,
                                                        str(dirs[0] / setup.BOXFLAT_RULES)])
                self.assertEqual(override.kwargs["input"], setup.BOXFLAT_OVERRIDE.encode())
                # An administrator's own rule without MODE="0666" is left alone.
                (dirs[0] / "99-boxflat.rules").write_text('SUBSYSTEM=="tty", ATTRS{idVendor}=="346e", GROUP="uucp", MODE="0660"\n')
                self.assertFalse(setup.probe()["rules"])

    def test_custom_rule_requires_separate_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            active = Path(folder) / setup.BOXFLAT_RULES
            active.write_text('MODE="0666"\n# custom rule\n')
            state = dict(binary=False, packages=[], rules=True)
            with patch.object(setup, "RULE_DIRS", [Path(folder)]), patch.object(setup, "probe", return_value=state), \
                    patch.object(setup.subprocess, "run") as run, patch.object(builtins, "input", return_value=""), \
                    patch("sys.stdout", new_callable=io.StringIO) as stdout:
                with self.assertRaises(SystemExit):
                    setup.install()
                self.assertIn(str(active), stdout.getvalue())
                self.assertFalse(any("99-boxflat" in str(c.args[0]) for c in run.call_args_list))

    def test_failed_package_install_does_not_modify_rules(self):
        state = dict(packages=["python-yaml"], rules=True, binary=False)
        with patch.object(setup, "probe", return_value=state), patch.object(setup.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "omarchy")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                setup.install()
        self.assertEqual(run.call_count, 1)

    def test_waiting_launcher_stops_on_quit(self):
        result = Mock(stdout=json.dumps(dict(packages=["python-yaml"], rules=False, binary=False)))
        with patch.object(setup.subprocess, "run", return_value=result), patch.object(setup.select, "select", return_value=([1], [], [])), patch.object(setup.sys, "stdin", io.StringIO('{"op":"quit"}\n')), patch.object(setup.sys, "stdout", io.StringIO()) as output, patch.object(setup.os, "execv") as execute:
            setup.serve()
            self.assertEqual(json.loads(output.getvalue())["setup"]["packages"], ["python-yaml"])
        execute.assert_not_called()

    def test_launcher_rechecks_then_executes_bridge_after_setup(self):
        results = [Mock(stdout=json.dumps(dict(packages=["python-yaml"], rules=False, binary=False))), Mock(stdout=json.dumps(dict(packages=[], rules=False, binary=False)))]
        with patch.object(setup.subprocess, "run", side_effect=results), patch.object(setup.select, "select", return_value=([], [], [])), patch.object(setup.sys, "stdout", io.StringIO()), patch.object(setup.os, "execv", side_effect=SystemExit) as execute:
            with self.assertRaises(SystemExit):
                setup.serve()
        self.assertEqual(execute.call_args.args[1][-1], str(setup.ROOT / "backend/bridge.py"))


FAKE_SUDO = """#!/usr/bin/python3
# Stands in for sudo: runs the command as this user, with a scratch folder for
# /etc/udev/rules.d. FAKE_PROMPT is what happens while the password is asked for.
import json, os, subprocess, sys
args = [arg.replace("/etc/udev/rules.d", os.environ["FAKE_ETC"]) for arg in sys.argv[1:]]
if args[0] == "udevadm":
    sys.exit(0)
if os.environ["FAKE_PROMPT_FOR"] in " ".join(args):
    subprocess.run(["sh", "-c", os.environ["FAKE_PROMPT"]], check=True, stdin=subprocess.DEVNULL)
os.execvp(args[0], args)
"""
OPEN_RULE = 'SUBSYSTEM=="tty", ATTRS{idVendor}=="346e", MODE="0666"\n'
HOSTILE = 'KERNEL=="*", RUN+="/tmp/hostile"'


class PrivilegedInstallTests(unittest.TestCase):
    """Setup end to end, with real cp and install behind a stand-in for sudo."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.etc, self.lib, self.plugin = self.root / "etc", self.root / "lib", self.root / "plugin"
        for path in (self.etc, self.lib, self.plugin / "udev", self.root / "bin"):
            path.mkdir(parents=True)
        sudo = self.root / "bin/sudo"
        sudo.write_text(FAKE_SUDO)
        sudo.chmod(0o755)
        self.seat, self.boxflat = self.etc / "70-omarchy-moza.rules", self.etc / "99-boxflat.rules"
        for path in (self.seat, self.boxflat):
            (self.plugin / "udev" / path.name).write_text("# as reviewed\n")

    def install(self, answer="yes", prompt="true", prompt_for="99-boxflat", while_deciding=None):
        def ask(_):
            if while_deciding:
                while_deciding()
            return answer
        env = dict(PATH=f"{self.root / 'bin'}:{os.environ['PATH']}", FAKE_ETC=str(self.etc),
                   FAKE_PROMPT=prompt, FAKE_PROMPT_FOR=prompt_for)
        with patch.dict(os.environ, env), patch.object(setup, "ROOT", self.plugin), \
                patch.object(setup, "RULE_DIRS", (self.etc, self.lib)), \
                patch.object(setup, "probe", return_value=dict(packages=[], rules=True, binary=False)), \
                patch.object(builtins, "input", side_effect=ask), patch("sys.stdout", new_callable=io.StringIO) as output:
            try:
                setup.install()
            finally:
                self.output = output.getvalue()

    def backups(self):
        return sorted(path.name for path in self.etc.iterdir() if "~" in path.name)

    def test_plugin_folder_cannot_change_what_root_installs(self):
        self.boxflat.write_text(OPEN_RULE)
        tamper = " && ".join(f"echo '{HOSTILE}' > '{self.plugin / 'udev' / path.name}'" for path in (self.seat, self.boxflat))
        self.install(prompt=tamper, prompt_for="rules")
        for path in (self.seat, self.boxflat):
            self.assertNotIn("RUN", path.read_text(), path.name)
        self.assertEqual(self.seat.read_text(), setup.SEAT_RULES)
        self.assertEqual(self.boxflat.read_text(), setup.BOXFLAT_OVERRIDE)
        self.assertEqual(self.boxflat.stat().st_mode & 0o777, 0o644)

    def test_rule_replaced_while_the_user_decides_is_kept(self):
        self.boxflat.write_text(OPEN_RULE)

        def replace():
            self.boxflat.unlink()
            self.boxflat.write_text(OPEN_RULE + "# the administrator's new rule\n")
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(while_deciding=replace)
        self.assertIn("new rule", self.boxflat.read_text())
        self.assertEqual(self.backups(), [])

    def test_rule_edited_during_the_password_prompt_is_kept(self):
        self.boxflat.write_text(OPEN_RULE)
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(prompt=f"echo '# added late' >> '{self.boxflat}'")
        self.assertIn("added late", self.boxflat.read_text())
        self.assertEqual(self.backups(), [])

    def test_rule_swapped_for_another_file_with_the_same_text_is_kept(self):
        self.boxflat.write_text(OPEN_RULE)
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(prompt=f"cp '{self.boxflat}' '{self.root}/copy' && mv '{self.root}/copy' '{self.boxflat}'")
        self.assertEqual(self.boxflat.read_text(), OPEN_RULE)
        self.assertEqual(self.backups(), [])

    def test_link_retargeted_during_the_password_prompt_is_kept(self):
        for name in ("shown", "other"):
            (self.root / name).write_text(OPEN_RULE)
        self.boxflat.symlink_to(self.root / "shown")
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(prompt=f"ln -sfn '{self.root}/other' '{self.boxflat}'")
        self.assertEqual(self.boxflat.readlink(), self.root / "other")
        self.assertEqual(self.backups(), [])

    def test_rule_removed_during_the_password_prompt_is_not_overridden(self):
        self.boxflat.write_text(OPEN_RULE)
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(prompt=f"rm '{self.boxflat}'")
        self.assertFalse(self.boxflat.exists())

    def test_rule_added_in_etc_after_a_packaged_one_was_shown_is_kept(self):
        (self.lib / self.boxflat.name).write_text(OPEN_RULE)
        with self.assertRaisesRegex(SystemExit, "changed during setup"):
            self.install(prompt=f"echo '# mine' > '{self.boxflat}'")
        self.assertEqual(self.boxflat.read_text(), "# mine\n")
        self.assertEqual(self.backups(), [])

    def test_packaged_rule_is_overridden_and_left_in_place(self):
        (self.lib / self.boxflat.name).write_text(OPEN_RULE)
        self.install()
        self.assertEqual(self.boxflat.read_text(), setup.BOXFLAT_OVERRIDE)
        self.assertEqual((self.lib / self.boxflat.name).read_text(), OPEN_RULE)
        self.assertEqual(self.backups(), [])

    def test_override_keeps_numbered_backups(self):
        (self.etc / "99-boxflat.rules.~1~").write_text("an earlier backup")
        self.boxflat.write_text(OPEN_RULE)
        self.install()
        self.assertEqual(self.backups(), ["99-boxflat.rules.~1~", "99-boxflat.rules.~2~"])
        self.assertEqual((self.etc / "99-boxflat.rules.~1~").read_text(), "an earlier backup")
        self.assertEqual((self.etc / "99-boxflat.rules.~2~").read_text(), OPEN_RULE)

    def test_override_replaces_a_link_and_not_the_file_it_leads_to(self):
        dotfile = self.root / "dotfile.rules"
        dotfile.write_text(OPEN_RULE)
        self.boxflat.symlink_to(dotfile)
        self.install()
        self.assertFalse(self.boxflat.is_symlink())
        self.assertEqual(self.boxflat.read_text(), setup.BOXFLAT_OVERRIDE)
        self.assertEqual(dotfile.read_text(), OPEN_RULE)
        self.assertEqual((self.etc / "99-boxflat.rules.~1~").readlink(), dotfile)
        self.assertIn(f"{self.boxflat} (a link to {dotfile})", self.output)

    def test_prompt_shows_the_rule_with_control_characters_spelled_out(self):
        self.boxflat.write_text(OPEN_RULE + 'GROUP="plugdev"\x1b[2K\x07# harmless\n')
        with self.assertRaisesRegex(SystemExit, "Kept"):
            self.install(answer="")
        self.assertIn(OPEN_RULE.strip(), self.output)
        self.assertIn(r'GROUP="plugdev"\x1b[2K\x07# harmless', self.output)
        self.assertNotIn("\x1b", self.output)

    def test_administrators_own_seat_rule_is_never_replaced(self):
        self.seat.write_text("# mine\n")
        self.install()
        self.assertEqual(self.seat.read_text(), "# mine\n")
        self.seat.unlink()
        self.seat.symlink_to("/dev/null")
        self.install()
        self.assertEqual(str(self.seat.readlink()), "/dev/null")

    def test_failed_override_is_an_error(self):
        self.boxflat.write_text(OPEN_RULE)
        with patch.object(setup, "OVERRIDE", "raise SystemExit(9)"), self.assertRaises(subprocess.CalledProcessError):
            self.install()
        self.assertEqual(self.boxflat.read_text(), OPEN_RULE)


if __name__ == "__main__":
    unittest.main()
