import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import config, render
from tests.testutil import LEGACY_OWNER

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "plugins" / "brainprint" / "scripts" / "advisory_hook.py"
PAGE = "Verify real state first. Prefer the smallest concrete change."


def make_brain(home, owner):
    """A BRAINPRINT_HOME with a config and a generated page; returns the loaded config."""
    home.mkdir(parents=True, exist_ok=True)
    (home / "brainprint.config.json").write_text(json.dumps({
        "owner_name": owner, "brain_dir": ".", "private_dir": "private",
        "session_sources": {}, "miner_cmd": "cat", "scorer_cmd": "cat",
        "holdout_days": 21, "max_pairs": 100,
    }))
    (home / "brain").mkdir(exist_ok=True)
    (home / "brain" / "page.md").write_text(PAGE + "\n")
    return home


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BRAINPRINT_")}
        env["HOME"] = str(self.tmp / "home")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def installed(self, owner):
        os.environ["BRAINPRINT_HOME"] = str(make_brain(self.tmp / "home" / owner, owner))
        cfg = config.load()
        return render.install(cfg)

    def test_possessive(self):
        self.assertEqual(render.possessive("Chris"), "Chris'")
        self.assertEqual(render.possessive("Dana"), "Dana's")

    def test_advisory_names_owner(self):
        self.assertIn("Chris' brain recommends",
                      (self.installed("Chris") / "advisory.md").read_text())
        self.assertIn("Dana's brain recommends",
                      (self.installed("Dana") / "advisory.md").read_text())

    def test_advisory_carries_the_choices_section_after_the_page(self):
        home = make_brain(self.tmp / "home" / "Dana", "Dana")
        (home / "brain" / "choices.md").write_text("# How Dana answers choices\nTakes the rec.\n")
        os.environ["BRAINPRINT_HOME"] = str(home)
        text = (render.install(config.load()) / "advisory.md").read_text()
        self.assertIn(PAGE.strip() + "\n\n# How Dana answers choices", text)

    def test_install_writes_claude_and_codex_marketplaces_for_the_plugin(self):
        plugin = self.installed("Dana")
        root = plugin.parent
        claude = json.loads((root / ".claude-plugin" / "marketplace.json").read_text())
        codex = json.loads((root / ".agents" / "plugins" / "marketplace.json").read_text())
        for m in (claude, codex):
            self.assertEqual(render.MARKETPLACE, m["name"])
            self.assertEqual(["brainprint"], [p["name"] for p in m["plugins"]])
        self.assertEqual("./plugin", claude["plugins"][0]["source"])
        self.assertEqual({"source": "local", "path": "./plugin"}, codex["plugins"][0]["source"])
        self.assertEqual("Dana", claude["owner"]["name"])

    def test_advisory_has_page_and_no_placeholders(self):
        text = (self.installed("Dana") / "advisory.md").read_text()
        self.assertIn(PAGE, text)
        self.assertNotIn("{{", text)
        self.assertNotIn("}}", text)
        self.assertIn("never grants authority", text)

    def test_all_plugin_manifests_name_owner(self):
        plugin = self.installed("Chris")
        for kind in (".claude-plugin", ".codex-plugin"):
            manifest = json.loads((plugin / kind / "plugin.json").read_text())
            iface = manifest.get("interface", manifest)
            self.assertIn("Chris' brain", iface["displayName"], kind)
            self.assertIn("Chris' brain", iface["defaultPrompt"], kind)
            self.assertNotIn("{{", json.dumps(manifest), kind)
        agy_manifest = json.loads((plugin / ".antigravity-plugin" / "plugin.json").read_text())
        self.assertEqual(agy_manifest["name"], "brainprint")
        self.assertIn("Chris' brain", agy_manifest["displayName"])
        self.assertIn("Chris' generated brain", agy_manifest["description"])
        self.assertNotIn("{{", json.dumps(agy_manifest))

    def test_plugin_copy_carries_hook(self):
        plugin = self.installed("Dana")
        self.assertTrue((plugin / "hooks" / "hooks.json").is_file())
        self.assertTrue((plugin / "hooks.json").is_file())
        self.assertTrue((plugin / "scripts" / "advisory_hook.py").is_file())

    def test_missing_page_is_an_error(self):
        home = make_brain(self.tmp / "home" / "nopage", "Dana")
        (home / "brain" / "page.md").unlink()
        os.environ["BRAINPRINT_HOME"] = str(home)
        with self.assertRaises(FileNotFoundError):
            render.install(config.load())

    def test_failed_prompt_write_restores_saved_mode(self):
        prompt = self.installed("Dana") / "advisory.md"
        before = prompt.read_text()
        write = render.sessions.write_atomic

        def fail_prompt(path, text):
            if path == prompt:
                raise OSError("cannot write prompt")
            write(path, text)

        with mock.patch.object(render.sessions, "write_atomic", side_effect=fail_prompt):
            with self.assertRaisesRegex(OSError, "cannot write prompt"):
                render.set_mode(config.load(), "autopilot")
        self.assertEqual(config.load()["mode"], "advisory")
        self.assertEqual(prompt.read_text(), before)

    def test_engine_templates_have_no_owner_name(self):
        for path in (ROOT / "plugins" / "brainprint").rglob("*"):
            if path.is_file() and path.suffix in {".md", ".json", ".py"}:
                self.assertNotIn(LEGACY_OWNER, path.read_text(), path)
        for path in (ROOT / "skills" / "decide" / "SKILL.md",
                     ROOT / "integrations" / "pi" / "brainprint-advisory.ts",
                     ROOT / "install.sh"):
            self.assertNotIn(LEGACY_OWNER, path.read_text(), path)


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("BRAINPRINT_")}
        self.env["HOME"] = str(self.tmp / "home")

    def run_hook(self, event=None, args=(), **env):
        out = subprocess.run([sys.executable, str(HOOK), *args],
                             input=json.dumps(event or {"hook_event_name": "SessionStart"}),
                             capture_output=True, text=True, env={**self.env, **env},
                             check=True)
        return json.loads(out.stdout)

    def rendered_home(self):
        home = make_brain(self.tmp / "home" / "bh", "Dana")
        with mock.patch.dict(os.environ, {"BRAINPRINT_HOME": str(home), "HOME": self.env["HOME"]}):
            render.install(config.load())
        return str(home)

    def test_injects_rendered_advisory(self):
        result = self.run_hook(BRAINPRINT_HOME=self.rendered_home())
        context = result["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Dana's brain recommends", context)
        self.assertIn(PAGE, context)
        self.assertIn("Default mode: advisory", context)

    def test_mode_changes_without_mining_and_survives_reinstall(self):
        home = self.rendered_home()
        env = {**self.env, "BRAINPRINT_HOME": home}
        path = Path(home) / "brainprint.config.json"
        original = json.loads(path.read_text())
        for mode in ("autopilot", "off", "advisory"):
            subprocess.run([sys.executable, str(ROOT / "brainprint"), "mode", mode],
                           env=env, capture_output=True, check=True)
            self.assertEqual(json.loads(path.read_text()), {**original, "mode": mode})
            result = self.run_hook(BRAINPRINT_HOME=home)
            if mode == "off":
                self.assertEqual(result, {})
            else:
                text = result["hookSpecificOutput"]["additionalContext"]
                self.assertIn(f"Default mode: {mode}", text)
                self.assertIn(PAGE, text)
                for phrase in ("brain autopilot", "brain advisory", "brain off",
                               "report-only", "reversible", "major", "approval"):
                    self.assertIn(phrase, text)
            with mock.patch.dict(os.environ, env, clear=True):
                render.install(config.load())
            self.assertEqual(result, self.run_hook(BRAINPRINT_HOME=home))

    def test_unknown_mode_does_not_change_the_installed_advisory(self):
        home = self.rendered_home()
        before = self.run_hook(BRAINPRINT_HOME=home)
        result = subprocess.run([sys.executable, str(ROOT / "brainprint"), "mode", "auto"],
                                env={**self.env, "BRAINPRINT_HOME": home}, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, self.run_hook(BRAINPRINT_HOME=home))
        self.assertNotIn("mode", json.loads((Path(home) / "brainprint.config.json").read_text()))

    def test_invalid_saved_mode_explains_how_to_repair_the_config(self):
        home = self.rendered_home()
        path = Path(home) / "brainprint.config.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "mode": "auto"}))
        result = subprocess.run([sys.executable, str(ROOT / "brainprint"), "mode", "advisory"],
                                env={**self.env, "BRAINPRINT_HOME": home},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"Edit 'mode' in {path}", result.stderr)
        self.assertIn("advisory, autopilot, off", result.stderr)

    def test_antigravity_format_injects_system_message(self):
        home = self.rendered_home()
        event = {
            "conversationId": "conv-123",
            "hookEventName": "SessionStart",
            "workspacePaths": [str(self.tmp / "dev")],
            "cwd": str(self.tmp / "dev"),
        }
        for args in ((), ("--format", "antigravity")):
            result = self.run_hook(event, args=args, BRAINPRINT_HOME=home)
            self.assertEqual(list(result.keys()), ["injectSteps"])
            steps = result["injectSteps"]
            self.assertEqual(len(steps), 1)
            msg = steps[0]["systemMessage"]["systemMessage"]
            self.assertIn("Dana's brain recommends", msg)
            self.assertIn(PAGE, msg)

    def test_antigravity_non_session_start_is_empty(self):
        home = self.rendered_home()
        event = {"conversationId": "conv-123", "hookEventName": "PreToolUse"}
        self.assertEqual(self.run_hook(event, args=("--format", "antigravity"), BRAINPRINT_HOME=home), {})

    def test_antigravity_scope_falls_back_to_workspace_paths(self):
        home = self.rendered_home()
        cfg_path = Path(home) / "brainprint.config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["scope"] = [str(self.tmp / "dev")]
        cfg_path.write_text(json.dumps(cfg))
        in_ev = {"hookEventName": "SessionStart", "workspacePaths": [str(self.tmp / "dev" / "p")]}
        out_ev = {"hookEventName": "SessionStart", "workspacePaths": [str(self.tmp / "other")]}
        self.assertIn("injectSteps", self.run_hook(in_ev, args=("--format", "antigravity"), BRAINPRINT_HOME=home))
        self.assertEqual({}, self.run_hook(out_ev, args=("--format", "antigravity"), BRAINPRINT_HOME=home))

    def test_disabled_is_empty(self):
        home = self.rendered_home()
        for off in ("0", "false", "OFF", "no"):
            self.assertEqual(self.run_hook(BRAINPRINT_HOME=home, BRAINPRINT_ADVISORY=off), {})

    def test_scope_limits_injection_to_listed_dirs(self):
        home = self.rendered_home()
        cfg_path = Path(home) / "brainprint.config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["scope"] = [str(self.tmp / "dev")]
        cfg_path.write_text(json.dumps(cfg))
        event = lambda cwd: {"hook_event_name": "SessionStart", "cwd": cwd}
        self.assertIn("hookSpecificOutput", self.run_hook(event(str(self.tmp / "dev" / "p")), BRAINPRINT_HOME=home))
        self.assertEqual({}, self.run_hook(event(str(self.tmp / "dev_old")), BRAINPRINT_HOME=home))
        self.assertEqual({}, self.run_hook(event(str(self.tmp / "other")), BRAINPRINT_HOME=home))

    def test_no_rendered_file_is_empty(self):
        self.assertEqual(self.run_hook(BRAINPRINT_HOME=str(self.tmp / "nothing")), {})
        home = make_brain(self.tmp / "unrendered", "Dana")
        self.assertEqual(self.run_hook(BRAINPRINT_HOME=str(home)), {})


class DecideSkillTest(unittest.TestCase):
    def test_frontmatter_and_full_brain(self):
        text = (ROOT / "skills" / "decide" / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\n"))
        front = text.split("---\n")[1]
        self.assertRegex(front, r"(?m)^name: decide$")
        self.assertRegex(front, r"(?m)^description: \S")
        self.assertIn("brain/full.md", text)
        for gone in ("predict.py", "self_improve.py", "log_prediction", "predictions.jsonl"):
            self.assertNotIn(gone, text)


if __name__ == "__main__":
    unittest.main()
