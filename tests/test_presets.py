import copy
import itertools
import os
import tomllib
import unittest
from pathlib import Path

from support import TempDirTestCase, build_sample_tree, init_repo, symlink_or_skip, write_config

from sk8r.config import load_config
from sk8r.presets import (
    PresetError,
    detect,
    load_preset,
    load_presets,
    parse_preset,
    parse_preset_text,
    parse_template,
    path_present,
    preset_names,
)
from sk8r.start import prepare_plan
from sk8r.tomlwriter import dump_profiles

STARTERS = [
    "django",
    "django-expo",
    "django-vite",
    "fastapi-vite",
    "node-next",
    "powershell-gui",
    "python-server",
    "vite",
]


def demo() -> dict:
    """A small valid preset as parsed TOML data; tests change one thing at a time."""
    return copy.deepcopy(
        {
            "preset_version": 1,
            "preset": {
                "name": "demo",
                "description": "A demo preset",
                "tags": ["python"],
                "maintainers": ["sk8r"],
                "written_for": {"python": "3.13"},
                "detect": ["{app_dir}/manage.py", "{app_dir}/settings.*"],
            },
            "params": {
                "app_dir": {"kind": "path", "default": "app", "description": "Folder"},
                "port": {"kind": "port", "default": "8000", "description": "Port"},
                "label": {"kind": "text", "default": "hello", "description": "A label"},
                "python": {
                    "kind": "prefix",
                    "default": "uv",
                    "description": "Runner",
                    "choices": {"uv": ["uv", "run"], "plain": []},
                },
            },
            "run": {
                "dev": {
                    "description": "Serves {label} on {port}",
                    "requires": ["{app_dir}/manage.py"],
                    "tabs": [
                        {
                            "title": "web",
                            "dir": "{app_dir}",
                            "commands": [["{python}", "python", "serve.py", "--port={port}"]],
                        }
                    ],
                    "variants": {"lan": {"replace": {"web": [["{python}", "python", "serve.py", "0.0.0.0:{port}"]]}}},
                }
            },
        }
    )


def issues_for(data: dict, stem: str = "demo") -> list[str]:
    with unittest.TestCase().assertRaises(PresetError) as caught:
        parse_preset(data, stem=stem, source="preset demo")
    return [str(issue) for issue in caught.exception.issues]


class PresetSchemaTests(unittest.TestCase):
    def test_demo_is_valid(self):
        preset = parse_preset(demo(), stem="demo", source="preset demo")
        self.assertEqual(preset.name, "demo")
        self.assertEqual(list(preset.params), ["app_dir", "port", "label", "python"])
        self.assertEqual(preset.params["python"].choices, {"uv": ("uv", "run"), "plain": ()})
        self.assertEqual(preset.written_for, {"python": "3.13"})

    def test_unknown_keys_get_suggestions_and_exact_locations_together(self):
        data = demo()
        data["presets"] = {}
        data["preset"]["maintainer"] = ["x"]
        data["params"]["port"]["defualt"] = "1"
        issues = issues_for(data)
        self.assertIn("presets: unknown key; did you mean 'preset'?", issues)
        self.assertIn("preset.maintainer: unknown key; did you mean 'maintainers'?", issues)
        self.assertIn("params.port.defualt: unknown key; did you mean 'default'?", issues)

    def test_tested_with_is_not_a_key_and_points_at_written_for(self):
        data = demo()
        data["preset"]["tested_with"] = data["preset"].pop("written_for")
        self.assertEqual(
            issues_for(data),
            [
                (
                    "preset.tested_with: unknown key; did you mean 'written_for'? "
                    "It names the tool versions the commands were written for"
                ),
                "preset.written_for: is required",
            ],
        )
        data = demo()
        data["preset"]["tested_with"] = {"python": "3.13"}
        self.assertEqual(len(issues_for(data)), 1)

    def test_required_keys(self):
        data = demo()
        del data["preset"]["written_for"], data["preset"]["detect"], data["params"]["port"]["description"], data["run"]
        issues = issues_for(data)
        for expected in [
            "preset.written_for: is required",
            "preset.detect: is required",
            "params.port.description: is required",
            "run: is required",
        ]:
            self.assertIn(expected, issues)

    def test_version(self):
        data = demo()
        data["preset_version"] = 2
        self.assertEqual(issues_for(data), ["preset_version: unsupported version 2; this sk8r reads version 1"])
        data["preset_version"] = "1"
        self.assertIn("preset_version: must be an integer, not a string", issues_for(data))

    def test_name_must_match_the_file_and_be_a_valid_name(self):
        self.assertEqual(
            issues_for(demo(), stem="other"), ["preset.name: 'demo' must match the file name 'other.toml'"]
        )
        data = demo()
        data["preset"]["name"] = "bad name"
        self.assertIn("is not a valid name", issues_for(data, stem="bad name")[0])

    def test_maintainers_are_github_handles_never_emails(self):
        data = demo()
        data["preset"]["maintainers"] = ["someone@example.com", "@handle", "ok-handle", "bad--handle", "under_score"]
        issues = issues_for(data)
        self.assertEqual(len(issues), 4)
        self.assertIn(
            "preset.maintainers[1]: 'someone@example.com' must be a GitHub handle without '@', never an email address",
            issues,
        )
        self.assertIn(
            "preset.maintainers[2]: '@handle' must be a GitHub handle without '@', never an email address", issues
        )
        self.assertTrue(issues[2].startswith("preset.maintainers[4]: 'bad--handle' is not a GitHub handle"))
        data["preset"]["maintainers"] = []
        self.assertEqual(issues_for(data), ["preset.maintainers: must not be empty"])

    def test_metadata_types(self):
        data = demo()
        data["preset"]["tags"] = "python"
        data["preset"]["written_for"] = {"python": 3.13}
        data["preset"]["detect"] = []
        issues = issues_for(data)
        self.assertIn("preset.tags: must be an array of strings, not a string", issues)
        self.assertIn("preset.written_for.python: must be a string, not a number", issues)
        self.assertIn("preset.detect: must not be empty", issues)

    def test_bad_kinds_and_parameter_names(self):
        data = demo()
        data["params"]["port"]["kind"] = "prot"
        data["params"]["label"]["kind"] = "number"
        data["params"]["Bad-Name"] = {"kind": "text", "default": "x", "description": "d"}
        issues = issues_for(data)
        self.assertIn("params.port.kind: unknown kind 'prot'; did you mean 'port'?", issues)
        self.assertIn("params.label.kind: unknown kind 'number'; use one of: path, port, text, prefix", issues)
        self.assertTrue(
            any(issue.startswith("params.Bad-Name: 'Bad-Name' is not a valid parameter name") for issue in issues)
        )

    def test_bad_defaults(self):
        cases = {
            ("port", "0"): "is not a port",
            ("port", "65536"): "is not a port",
            ("port", "80.0"): "is not a port",
            ("port", "0080"): "is not a port",
            ("port", "9" * 5000): "is not a port",
            ("app_dir", "../outside"): "must not contain '..'",
            ("app_dir", "/abs"): "not absolute",
            ("app_dir", "back\\slash"): "forward slashes",
            ("label", "  "): "must not be empty",
            ("label", "two\nlines"): "control characters",
            ("python", "pip"): "'pip' is not a choice; choices: uv, plain",
        }
        for (name, default), fragment in cases.items():
            with self.subTest(name=name, default=default):
                data = demo()
                data["params"][name]["default"] = default
                issues = issues_for(data)
                self.assertEqual(len(issues), 1, issues)
                self.assertTrue(issues[0].startswith(f"params.{name}.default: "), issues)
                self.assertIn(fragment, issues[0])
        data = demo()
        data["params"]["port"]["default"] = 8000
        self.assertEqual(issues_for(data), ["params.port.default: must be a string, not an integer"])

    def test_choices_rules(self):
        data = demo()
        del data["params"]["python"]["choices"]
        self.assertTrue(issues_for(data)[0].startswith('params.python.choices: is required for kind "prefix"'))
        data = demo()
        data["params"]["python"]["choices"] = {"uv": "uv run", "plain": [1]}
        issues = issues_for(data)
        self.assertTrue(issues[0].startswith("params.python.choices.uv: must be an array of arguments"))
        self.assertTrue(issues[1].startswith("params.python.choices.plain: must be an array of arguments"))
        data = demo()
        data["params"]["port"]["choices"] = {"a": []}
        self.assertEqual(issues_for(data), ['params.port.choices: is only allowed for kind "prefix"'])

    def test_undeclared_and_malformed_placeholders(self):
        data = demo()
        data["run"]["dev"]["description"] = "On {prot}"
        data["run"]["dev"]["tabs"][0]["commands"][0][3] = "--port={port"
        data["run"]["dev"]["tabs"][0]["dir"] = "{app dir}"
        data["run"]["dev"]["variants"]["lan"]["replace"]["web"][0][2] = "stray}"
        data["preset"]["detect"][0] = "{nope}/manage.py"
        issues = issues_for(data)
        self.assertIn(
            "run.dev.description: uses the undeclared parameter 'prot' (did you mean 'port'?); "
            "declared: app_dir, port, label, python",
            issues,
        )
        self.assertIn(
            "run.dev.tabs[1].commands[1][4]: has '{' without a closing '}'; write '{{' for a literal brace", issues
        )
        self.assertTrue(
            any(issue.startswith("run.dev.tabs[1].dir: has a malformed placeholder '{app dir}'") for issue in issues)
        )
        self.assertIn(
            "run.dev.variants.lan.replace.web[1][3]: has '}' without an opening '{'; write '}}' for a literal brace",
            issues,
        )
        self.assertTrue(
            any(issue.startswith("preset.detect[1]: uses the undeclared parameter 'nope'") for issue in issues)
        )

    def test_prefix_misuse(self):
        cases = {
            "inside a larger string": lambda data: data["run"]["dev"]["tabs"][0]["commands"][0].__setitem__(
                1, "{python}-m"
            ),
            "in a description": lambda data: data["run"]["dev"].__setitem__("description", "{python} {label} {port}"),
            "as a folder": lambda data: data["run"]["dev"]["tabs"][0].__setitem__("dir", "{python}"),
            "as a required path": lambda data: data["run"]["dev"]["requires"].__setitem__(0, "{python}"),
            "in detect": lambda data: data["preset"]["detect"].__setitem__(0, "{python}"),
        }
        for label, change in cases.items():
            with self.subTest(label):
                data = demo()
                change(data)
                issues = issues_for(data)
                self.assertTrue(
                    any(
                        "the prefix parameter 'python' must be a whole argument of a command" in issue
                        for issue in issues
                    ),
                    issues,
                )

    def test_unused_parameter(self):
        data = demo()
        data["run"]["dev"]["description"] = "No label"
        self.assertEqual(issues_for(data), ["params.label: is declared but never used in [run] or detect"])

    def test_every_prefix_choice_must_render_to_valid_settings(self):
        data = demo()
        data["run"]["dev"]["tabs"][0]["commands"] = [["{python}"]]
        issues = issues_for(data)
        self.assertEqual(len(issues), 1, issues)
        self.assertTrue(issues[0].startswith("run.dev.tabs[1].commands[1]: must be a non-empty array of arguments"))
        self.assertTrue(issues[0].endswith("(rendered with python=plain)"))

        data = demo()
        data["params"]["python"]["choices"]["blank"] = [" "]
        self.assertTrue(
            any(
                "the program name must not be empty (rendered with python=blank)" in issue for issue in issues_for(data)
            )
        )

    def test_rendered_profiles_go_through_the_settings_validator(self):
        data = demo()
        data["run"]["dev"]["tabs"][0]["titel"] = "x"
        data["run"]["dev"]["variants"]["lan"]["replace"] = {"missing": [["x"]]}
        data["run"]["bad name"] = {"tabs": [{"title": "t", "commands": [["x"]]}]}
        issues = issues_for(data)
        self.assertIn("run.dev.tabs[1].titel: unknown key; did you mean 'title'?", issues)
        self.assertIn(
            "run.dev.variants.lan.replace.missing: no tab titled 'missing' in this profile (tabs: web)", issues
        )
        self.assertTrue(
            any(issue.startswith("run.bad name: 'bad name' is not a valid profile name") for issue in issues)
        )

    def test_detect_globs_in_one_folder_and_the_last_part(self):
        data = demo()
        data["preset"]["detect"] = ["{app_dir}/*/x/*/manage.py", "../x"]
        issues = issues_for(data)
        self.assertTrue(
            issues[0].startswith("preset.detect[1]: 'app/*/x/*/manage.py' may use '*' in one folder"), issues
        )
        self.assertEqual(issues[1], "preset.detect[2]: '../x' must not contain '..'")

    def test_invalid_toml_text(self):
        with self.assertRaises(PresetError) as caught:
            parse_preset_text("preset_version = ", stem="demo")
        self.assertIn("preset demo: is not valid TOML", str(caught.exception))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.preset = parse_preset(demo(), stem="demo", source="preset demo")

    def test_writer_preserves_explicit_empty_setup(self):
        run = self.preset.render()
        run["dev"]["setup"] = []
        self.assertEqual(tomllib.loads(dump_profiles(run)), {"run": run})

    def test_conditional_setup_rendering_and_validation(self):
        data = demo()
        data["run"]["dev"]["setup"] = [
            {"description": "Always {label}", "commands": [["echo", "{port}"]]},
            {
                "when": {"python": "uv"},
                "description": "Install",
                "dir": "{app_dir}",
                "commands": [["{python}", "python", "install.py"]],
                "ready": ["{app_dir}/.venv"],
            },
            {"when": {"python": "plain"}, "description": "Plain", "commands": [["python", "install.py"]]},
        ]
        preset = parse_preset(data, stem="demo", source="demo")
        for choice in ("uv", "plain"):
            run = preset.render({"python": choice})
            entries = run["dev"]["setup"]
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["description"], "Always hello")
            self.assertTrue(all("when" not in entry for entry in entries))
            self.assertEqual(tomllib.loads(dump_profiles(run)), {"run": run})
        self.assertEqual(preset.render()["dev"]["setup"][1]["commands"], [["uv", "run", "python", "install.py"]])
        for condition in ([], {"missing": "uv"}, {"port": "8000"}, {"python": "bad"}, {"python": []}):
            bad = copy.deepcopy(data)
            bad["run"]["dev"]["setup"][1]["when"] = condition
            self.assertTrue(any(".when" in issue for issue in issues_for(bad)))
        bad = copy.deepcopy(data)
        bad["run"]["dev"]["setup"][2]["typo"] = True
        self.assertTrue(any("typo: unknown key" in issue for issue in issues_for(bad)))
        bad = copy.deepcopy(data)
        bad["run"]["dev"]["setup"][2]["description"] = "{missing}"
        self.assertTrue(any("undeclared parameter" in issue for issue in issues_for(bad)))
        bad = copy.deepcopy(data)
        bad["run"]["dev"]["setup"][2]["commands"] = [["{python}"]]
        self.assertTrue(any("rendered with python=plain" in issue for issue in issues_for(bad)))

    def test_conditions_are_anded_and_unmatched_choices_have_no_setup(self):
        data = demo()
        data["params"]["other"] = copy.deepcopy(data["params"]["python"])
        data["run"]["dev"]["setup"] = [
            {"when": {"python": "uv", "other": "plain"}, "description": "Install", "commands": [["uv", "sync"]]}
        ]
        # Conditions themselves count as using a parameter.
        preset = parse_preset(data, stem="demo", source="demo")
        self.assertNotIn("setup", preset.render()["dev"])
        self.assertEqual(len(preset.render({"other": "plain"})["dev"]["setup"]), 1)

    def test_defaults(self):
        run = self.preset.render()
        self.assertEqual(run["dev"]["description"], "Serves hello on 8000")
        self.assertEqual(run["dev"]["requires"], ["app/manage.py"])
        self.assertEqual(run["dev"]["tabs"][0]["dir"], "app")
        self.assertEqual(run["dev"]["tabs"][0]["commands"], [["uv", "run", "python", "serve.py", "--port=8000"]])
        self.assertEqual(
            run["dev"]["variants"]["lan"]["replace"]["web"], [["uv", "run", "python", "serve.py", "0.0.0.0:8000"]]
        )

    def test_set_values_substitute_inside_strings_and_splice_prefixes(self):
        run = self.preset.render({"port": "9001", "python": "plain", "app_dir": "./srv/", "label": "ünï {x}"})
        self.assertEqual(run["dev"]["description"], "Serves ünï {x} on 9001")
        self.assertEqual(run["dev"]["requires"], ["srv/manage.py"])
        self.assertEqual(run["dev"]["tabs"][0]["dir"], "srv")
        self.assertEqual(run["dev"]["tabs"][0]["commands"], [["python", "serve.py", "--port=9001"]])
        self.assertEqual(run["dev"]["variants"]["lan"]["replace"]["web"], [["python", "serve.py", "0.0.0.0:9001"]])

    def test_rendering_does_not_change_the_preset(self):
        before = copy.deepcopy(self.preset.run)
        self.preset.render({"python": "plain"}, {"dev": "web"})
        self.assertEqual(self.preset.run, before)

    def test_literal_braces(self):
        data = demo()
        data["run"]["dev"]["tabs"][0]["commands"][0][3] = '--json={{"port": {port}}}'
        data["run"]["dev"]["hint"] = "{{port}} is written {{{{port}}}}"
        run = parse_preset(data, stem="demo", source="preset demo").render()
        self.assertEqual(run["dev"]["tabs"][0]["commands"][0][-1], '--json={"port": 8000}')
        self.assertEqual(run["dev"]["hint"], "{port} is written {{port}}")

    def test_parse_template(self):
        self.assertEqual(
            parse_template("a{b}c{{d}}{e_1}"), [("text", "a"), ("param", "b"), ("text", "c{d}"), ("param", "e_1")]
        )
        self.assertEqual(parse_template(""), [])
        for bad in ["{", "}", "{}", "{a b}", "{A}", "{a", "a}b", "{1a}", "{a{b}}"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_template(bad)

    def test_set_values_are_checked_by_kind_and_reported_together(self):
        with self.assertRaises(PresetError) as caught:
            self.preset.render(
                {"port": "70000", "app_dir": "C:/abs", "label": "", "python": "poetry", "prot": "1"},
                {"nope": "x", "dev": "bad name"},
            )
        issues = [str(issue) for issue in caught.exception.issues]
        self.assertEqual(len(issues), 7, issues)
        self.assertIn(
            "--set port: '70000' is not a port; use a whole number from 1 to 65535, written as digits", issues
        )
        self.assertIn("--set app_dir: 'C:/abs' must be relative to the repository, not a drive path", issues)
        self.assertIn("--set label: must not be empty", issues)
        self.assertIn("--set python: 'poetry' is not a choice; choices: uv, plain", issues)
        self.assertIn(
            "--set prot: unknown parameter 'prot' (did you mean 'port'?); "
            "parameters: app_dir=app, port=8000, label=hello, python=uv (uv, plain)",
            issues,
        )
        self.assertIn("--rename nope=x: the preset has no profile 'nope'; its profiles: dev", issues)
        self.assertTrue(
            any(issue.startswith("--rename dev=bad name: 'bad name' is not a valid profile name") for issue in issues)
        )
        self.assertTrue(caught.exception.describe().startswith("preset demo has 7 problems:"))

    def test_port_and_text_edges(self):
        for port in ["1", "65535"]:
            self.assertIn(port, self.preset.render({"port": port})["dev"]["description"])
        for port in ["", "0", "65536", "-1", "+80", " 80", "8e3", "٨٠"]:
            with self.subTest(port=port), self.assertRaises(PresetError):
                self.preset.render({"port": port})
        for label in ["tab\there", "nul\0", "del\x7f"]:
            with self.subTest(label=label), self.assertRaises(PresetError):
                self.preset.render({"label": label})

    def test_rename(self):
        data = demo()
        data["run"]["other"] = {"tabs": [{"title": "t", "commands": [["x"]]}]}
        preset = parse_preset(data, stem="demo", source="preset demo")
        self.assertEqual(list(preset.render(renames={"dev": "web"})), ["web", "other"])
        self.assertEqual(list(preset.render(renames={"dev": "other", "other": "dev"})), ["other", "dev"])
        with self.assertRaises(PresetError) as caught:
            preset.render(renames={"dev": "other"})
        self.assertIn("two profiles would be named 'other'", str(caught.exception))

    def test_detect_paths_follow_values(self):
        self.assertEqual(self.preset.detect_paths(), ("app/manage.py", "app/settings.*"))
        self.assertEqual(self.preset.detect_paths({"app_dir": "."}), ("manage.py", "settings.*"))
        with self.assertRaises(PresetError):
            self.preset.detect_paths({"app_dir": "a*/b*"})  # two wildcard folders


class CatalogueTests(TempDirTestCase):
    def test_starter_presets_are_shipped(self):
        self.assertEqual(preset_names(), STARTERS)
        self.assertEqual([preset.name for preset in load_presets()], STARTERS)

    def test_metadata_meets_the_benchmark(self):
        for preset in load_presets():
            with self.subTest(preset=preset.name):
                self.assertEqual(preset.maintainers, ("sk8r",))
                self.assertTrue(preset.tags)
                self.assertTrue(preset.written_for)
                self.assertTrue(preset.detect)
                self.assertTrue(all(param.description for param in preset.params.values()))
                self.assertTrue(all(profile.get("description") for profile in preset.run.values()))

    def test_unknown_preset(self):
        with self.assertRaises(PresetError) as caught:
            load_preset("django-vit")
        self.assertIn(
            "no preset named 'django-vit' (did you mean 'django-vite'?); available: django, django-expo,",
            str(caught.exception),
        )

    def test_every_preset_renders_validates_and_plans_for_every_prefix_choice(self):
        count = 0
        for preset in load_presets():
            prefixes = [param for param in preset.params.values() if param.kind == "prefix"]
            for index, combination in enumerate(itertools.product(*(param.choices for param in prefixes))):
                overrides = dict(zip((param.name for param in prefixes), combination))
                with self.subTest(preset=preset.name, **overrides):
                    run = preset.render(overrides)
                    text = dump_profiles(run)
                    self.assertEqual(tomllib.loads(text), {"run": run})

                    root = init_repo(self.tmp / f"{preset.name}-{index}")
                    write_config(root, f'schema_version = 1\n\n[project]\nname = "sample"\n\n{text}')
                    config = load_config(root)
                    if preset.name in ("django", "django-vite", "django-expo"):
                        self.assertEqual(config.run["dev"].env, run["dev"]["env"])
                        self.assertEqual(run["dev"]["env"]["defaults"]["SECRET_KEY"], "{generate:secret}")
                    expected = []
                    if "python" in overrides and overrides["python"] not in ("plain", "venv"):
                        expected.append((overrides["python"], "sync" if overrides["python"] == "uv" else "install"))
                    if "node" in overrides:
                        expected.append((overrides["node"], "install"))
                    if overrides.get("python") == "venv":
                        expected.append(("python", "-m", "venv", ".venv"))
                    if overrides.get("modules") == "file":
                        expected.append(
                            (
                                *("pwsh", "-NoProfile", "-Command", "Install-PSResource"),
                                *("-RequiredResourceFile", "RequiredResources.psd1"),
                                *("-Scope", "CurrentUser", "-TrustRepository", "-Quiet"),
                            )
                        )
                    profile = next(iter(config.run.values()))
                    self.assertEqual([entry.commands[0] for entry in profile.setup], expected)
                    self.assertNotIn("when =", text)
                    self.assertEqual(list(config.run), list(run))
                    build_sample_tree(root, config)
                    for profile in config.run.values():
                        for variant in [None, *profile.variants]:
                            plan = prepare_plan(config, profile.name, variant)
                            self.assertEqual(len(plan.tabs), len(profile.tabs))
                            for tab in plan.tabs:
                                self.assertTrue(tab.folder.is_dir())
                                self.assertTrue(all(command and command[0].strip() for command in tab.commands))
                                self.assertFalse(
                                    any("{" in argument for command in tab.commands for argument in command)
                                )
                    count += 1
        self.assertEqual(count, 4 + 12 + 12 + 12 + 3 + 2 + 4 + 3)

    def test_django_expo_defaults_are_the_reference_setup(self):
        run = load_preset("django-expo").render()
        dev = run["dev"]
        self.assertEqual(dev["requires"], ["frontend/package.json"])
        self.assertEqual([tab["title"] for tab in dev["tabs"]], ["backend", "worker", "app"])
        self.assertEqual([tab["dir"] for tab in dev["tabs"]], ["backend", "backend", "frontend"])
        self.assertEqual(
            dev["tabs"][0]["commands"],
            [
                ["poetry", "run", "python", "manage.py", "migrate"],
                ["poetry", "run", "python", "manage.py", "runserver_plus", "8000"],
            ],
        )
        self.assertEqual(dev["tabs"][1]["commands"], [["poetry", "run", "python", "manage.py", "run_worker"]])
        self.assertEqual(dev["tabs"][2]["commands"], [["pnpm", "web"]])
        phone = dev["variants"]["phone"]["replace"]
        self.assertEqual(
            phone["backend"][-1], ["poetry", "run", "python", "manage.py", "runserver_plus", "0.0.0.0:8000"]
        )
        self.assertEqual(phone["app"], [["pnpm", "app"]])
        npm = load_preset("django-expo").render({"node": "npm", "python": "plain", "port": "8010"})["dev"]
        self.assertEqual(npm["tabs"][2]["commands"], [["npm", "run", "web"]])
        self.assertEqual(npm["tabs"][0]["commands"][1], ["python", "manage.py", "runserver_plus", "8010"])

    def test_django_localhost_and_lan(self):
        run = load_preset("django").render()["dev"]
        self.assertEqual(run["tabs"][0]["commands"][0][-1], "8000")
        self.assertEqual(run["variants"]["lan"]["replace"]["server"][0][-1], "0.0.0.0:8000")
        self.assertIn("127.0.0.1", run["tabs"][0]["check_url"])

    def test_django_vite_passes_script_arguments_correctly_for_each_package_manager(self):
        preset = load_preset("django-vite")
        expected = {
            "pnpm": (["pnpm", "dev"], ["pnpm", "dev", "--host"]),
            "npm": (["npm", "run", "--", "dev"], ["npm", "run", "--", "dev", "--host"]),
            "yarn": (["yarn", "dev"], ["yarn", "dev", "--host"]),
        }
        for node, (dev, lan) in expected.items():
            with self.subTest(node=node):
                run = preset.render({"node": node})["dev"]
                self.assertEqual(run["tabs"][1]["commands"], [dev])
                self.assertEqual(run["variants"]["lan"]["replace"]["frontend"], [lan])
        run = preset.render()["dev"]
        self.assertEqual(run["tabs"][0]["commands"][1], ["uv", "run", "python", "manage.py", "runserver", "8000"])
        self.assertEqual(run["variants"]["lan"]["replace"]["backend"][1][-1], "0.0.0.0:8000")

    def test_fastapi_vite_takes_the_app_path(self):
        preset = load_preset("fastapi-vite")
        self.assertEqual(
            preset.render()["dev"]["tabs"][0]["commands"],
            [["uv", "run", "uvicorn", "app.main:app", "--reload", "--port", "8000"]],
        )
        run = preset.render({"app": "api.server:create_app", "python": "plain", "port": "9000", "backend_dir": "."})
        self.assertEqual(
            run["dev"]["tabs"][0]["commands"], [["uvicorn", "api.server:create_app", "--reload", "--port", "9000"]]
        )
        self.assertEqual(run["dev"]["tabs"][0]["dir"], ".")

    def test_node_next_and_python_server(self):
        run = load_preset("node-next").render()["dev"]
        self.assertEqual((run["requires"], run["tabs"][0]["dir"]), (["package.json"], "."))
        self.assertEqual(run["variants"]["prod"]["replace"]["app"], [["pnpm", "build"], ["pnpm", "start"]])
        run = load_preset("node-next").render({"node": "npm", "dir": "web"})["dev"]
        self.assertEqual(run["requires"], ["web/package.json"])
        self.assertEqual(run["variants"]["prod"]["replace"]["app"], [["npm", "run", "build"], ["npm", "run", "start"]])
        serve = load_preset("python-server").render()["serve"]
        self.assertEqual(serve["tabs"][0]["commands"], [["python", "-m", "http.server", "8000"]])
        serve = load_preset("python-server").render({"python": "uv", "dir": "public", "port": "8123"})["serve"]
        self.assertEqual(
            serve["tabs"][0],
            {"title": "server", "dir": "public", "commands": [["uv", "run", "python", "-m", "http.server", "8123"]]},
        )

    def test_powershell_gui_runs_the_app_and_its_checks(self):
        preset = load_preset("powershell-gui")
        run = preset.render()
        self.assertEqual(list(run), ["dev", "check"])
        self.assertEqual(run["dev"]["requires"], ["App.ps1"])
        self.assertEqual(
            run["dev"]["tabs"], [{"title": "app", "dir": ".", "commands": [["pwsh", "-NoProfile", "-File", "App.ps1"]]}]
        )
        self.assertNotIn("setup", run["dev"])  # no module list, no install
        check = run["check"]
        self.assertEqual([tab["title"] for tab in check["tabs"]], ["test", "lint"])
        self.assertEqual(check["tabs"][0]["commands"], [["pwsh", "-NoProfile", "-Command", "Invoke-Pester"]])
        self.assertEqual(
            check["tabs"][1]["commands"],
            [["pwsh", "-NoProfile", "-Command", "Invoke-ScriptAnalyzer", "-Path", ".", "-Recurse"]],
        )
        self.assertEqual(
            check["setup"][0]["commands"][0][3:6], ["Install-PSResource", "-Name", "Pester,PSScriptAnalyzer"]
        )

        run = preset.render({"dir": "app", "script": "src/Main.ps1", "modules": "file"})
        self.assertEqual(run["dev"]["requires"], ["app/src/Main.ps1"])
        self.assertEqual(
            run["dev"]["tabs"][0],
            {"title": "app", "dir": "app", "commands": [["pwsh", "-NoProfile", "-File", "src/Main.ps1"]]},
        )
        setup = run["dev"]["setup"]
        self.assertEqual(len(setup), 1)
        self.assertEqual(setup[0]["dir"], "app")
        self.assertEqual(setup[0]["inputs"], ["app/RequiredResources.psd1"])
        self.assertIn("-RequiredResourceFile", setup[0]["commands"][0])

    def test_powershell_gui_never_puts_a_value_inside_a_powershell_command(self):
        # Text after -Command is parsed by PowerShell, so it must be fixed words; values go only after -File.
        run = load_preset("powershell-gui").render({"dir": "a;b", "script": "x$(y).ps1", "modules": "file"})
        commands = [
            command
            for profile in run.values()
            for entry in [*profile["tabs"], *profile.get("setup", [])]
            for command in entry["commands"]
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(command[:2], ["pwsh", "-NoProfile"])
                self.assertNotIn("-ExecutionPolicy", command)
                if "-Command" in command:
                    self.assertFalse(any("a;b" in part or "$(" in part for part in command))
        self.assertIn(["pwsh", "-NoProfile", "-File", "x$(y).ps1"], commands)


class VitePresetTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.assertIn("vite", preset_names())
        self.preset = load_preset("vite")

    def test_default_profile_runs_one_loopback_server(self):
        self.assertEqual(self.preset.written_for["vite"], "7")
        run = self.preset.render()
        self.assertEqual(list(run), ["dev"])
        dev = run["dev"]
        self.assertNotIn("variants", dev)
        self.assertEqual(
            dev["tabs"],
            [
                {
                    "title": "app",
                    "dir": ".",
                    "commands": [["pnpm", "dev", "--host", "127.0.0.1", "--port", "5173", "--strictPort"]],
                    "check_url": "http://127.0.0.1:5173/",
                }
            ],
        )

    def test_package_managers_forward_the_custom_port(self):
        for node, prefix in (
            ("pnpm", ["pnpm"]),
            ("npm", ["npm", "run", "--"]),
            ("yarn", ["yarn"]),
        ):
            with self.subTest(node=node):
                dev = self.preset.render({"node": node, "port": "4301", "dir": "web"})["dev"]
                self.assertEqual(dev["requires"], ["web/package.json"])
                (tab,) = dev["tabs"]
                self.assertEqual(tab["dir"], "web")
                self.assertEqual(
                    tab["commands"], [[*prefix, "dev", "--host", "127.0.0.1", "--port", "4301", "--strictPort"]]
                )
                self.assertEqual(tab["check_url"], "http://127.0.0.1:4301/")

    def test_invalid_ports_are_rejected(self):
        for port in ("0", "65536", "abc"):
            with self.subTest(port=port), self.assertRaisesRegex(PresetError, "is not a port"):
                self.preset.render({"port": port})

    def test_both_default_markers_are_needed_for_full_detection(self):
        self.assertEqual(detect(self.tmp, [self.preset]), [])
        (self.tmp / "package.json").write_text("{}", encoding="utf-8")
        (partial,) = detect(self.tmp, [self.preset])
        self.assertFalse(partial.full)
        self.assertEqual(partial.missing, ("vite.config.*",))
        (self.tmp / "vite.config.ts").touch()
        (full,) = detect(self.tmp, [self.preset])
        self.assertTrue(full.full)
        self.assertEqual(full.found, ("package.json", "vite.config.*"))

    def test_lockfile_inference_selects_one_matching_setup(self):
        app = self.tmp / "web"
        app.mkdir()
        for node, filename, ready in (
            ("pnpm", "pnpm-lock.yaml", ["web/node_modules"]),
            ("npm", "package-lock.json", ["web/node_modules"]),
            ("yarn", "yarn.lock", None),
        ):
            with self.subTest(node=node):
                lockfile = app / filename
                lockfile.touch()
                self.addCleanup(lockfile.unlink, missing_ok=True)
                info = self.preset.identify(self.tmp, {"dir": "web"})["node"]
                self.assertEqual(info, {"value": node, "source": "inferred", "evidence": [f"web/{filename}"]})
                override = self.preset.identify(self.tmp, {"dir": "web", "node": "yarn"})["node"]
                self.assertEqual((override["value"], override["source"]), ("yarn", "explicit"))
                (setup,) = self.preset.render({"dir": "web", "node": info["value"]})["dev"]["setup"]
                self.assertEqual(setup["commands"], [[node, "install"]])
                self.assertEqual(setup["dir"], "web")
                self.assertEqual(setup["inputs"], [f"web/{filename}"])
                self.assertEqual(setup.get("ready"), ready)
                lockfile.unlink()


def snapshot(root: Path) -> list[tuple[str, int, int]]:
    return sorted(
        (
            str(Path(folder, name).relative_to(root)),
            os.lstat(Path(folder, name)).st_size,
            os.lstat(Path(folder, name)).st_mtime_ns,
        )
        for folder, folders, files in os.walk(root)
        for name in [*folders, *files]
    )


class DetectTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "repo"
        self.root.mkdir()

    def touch(self, relative: str) -> None:
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"")

    def test_path_present(self):
        self.touch("frontend/vite.config.ts")
        self.touch("frontend/package.json")
        self.touch("frontend/nested/next.config.mjs")
        present = [
            "frontend",
            "frontend/package.json",
            "./frontend//package.json",
            "frontend/vite.config.*",
            "frontend/*.json",
            "frontend/*",
            "*",
            "frontend/v*.config.t*",
            "*/package.json",
            "frontend/*/next.config.mjs",
            "*/nested/next.config.*",
            "frontend/vite.config.ts | backend",
            "backend | frontend/*/next.config.*",
        ]
        absent = [
            "backend",
            "frontend/next.config.*",
            "frontend/*.config.js",
            "*/*/next.config.mjs",
            "frontend/*/vite.config.*",
            "backend | frontend/*/missing",
            "vite.config.*",
            "../repo/frontend",
            "/frontend",
            "frontend\\package.json",
            "",
            "frontend/vite.config.ts/*",
            "frontend/vite?config.ts",
            "frontend/[v]ite.config.ts",
        ]
        for pattern in present:
            with self.subTest(present=pattern):
                self.assertTrue(path_present(self.root, pattern))
        for pattern in absent:
            with self.subTest(absent=pattern):
                self.assertFalse(path_present(self.root, pattern))

    def test_links_leading_outside_count_as_absent(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "manage.py").write_bytes(b"")
        symlink_or_skip(self, self.root / "backend", outside)
        self.assertFalse(path_present(self.root, "backend/manage.py"))
        self.assertFalse(path_present(self.root, "backend/manage.*"))

    def test_full_matches_come_before_partial_ones_and_nothing_is_written(self):
        for relative in ["backend/manage.py", "frontend/package.json", "frontend/vite.config.ts", "package.json"]:
            self.touch(relative)
        before = snapshot(self.root)
        results = detect(self.root, load_presets())
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(
            [(item.preset.name, item.full, len(item.found), len(item.missing)) for item in results],
            [
                ("django-vite", True, 3, 0),
                ("django-expo", False, 2, 1),
                ("fastapi-vite", False, 2, 1),
                ("node-next", False, 1, 1),
                ("vite", False, 1, 1),
            ],
        )
        self.assertEqual(results[0].found, ("backend/manage.py", "frontend/package.json", "frontend/vite.config.*"))
        self.assertEqual(results[1].missing, ("frontend/app.* | frontend/apps/*/app.*",))

    def test_powershell_gui_marker_and_module_list(self):
        preset = load_preset("powershell-gui")
        self.touch("Other.ps1")
        self.assertEqual(detect(self.root, [preset]), [])
        self.touch("App.ps1")
        self.assertEqual(
            [(item.preset.name, item.full) for item in detect(self.root, load_presets())], [("powershell-gui", True)]
        )
        self.assertEqual(preset.identify(self.root)["modules"]["value"], "none")
        self.touch("RequiredResources.psd1")
        found = preset.identify(self.root)["modules"]
        self.assertEqual(
            (found["value"], found["source"], found["evidence"]), ("file", "inferred", ["RequiredResources.psd1"])
        )

    def test_no_matches_in_an_empty_folder(self):
        self.assertEqual(detect(self.root, load_presets()), [])

    def test_expo_and_next_markers(self):
        for relative in ["backend/manage.py", "frontend/package.json", "frontend/app.config.ts"]:
            self.touch(relative)
        self.assertEqual(detect(self.root, [load_preset("django-expo")])[0].full, True)
        self.touch("next.config.mjs")
        self.touch("package.json")
        self.touch("index.html")
        names = [item.preset.name for item in detect(self.root, load_presets()) if item.full]
        self.assertEqual(names, ["django-expo", "node-next", "python-server"])


if __name__ == "__main__":
    unittest.main()
