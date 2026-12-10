import json
from pathlib import Path

import pytest

from modkit import fomod

MODULE_XML = """<config xmlns="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>Cool Mod</moduleName>
  <requiredInstallFiles>
    <folder source="core" destination="" />
  </requiredInstallFiles>
  <installSteps order="Explicit">
    <installStep name="Main">
      <optionalFileGroups order="Explicit">
        <group name="Variant" type="SelectExactlyOne">
          <plugins order="Explicit">
            <plugin name="Red">
              <description>red one</description>
              <files><folder source="opt-red" destination="textures" /></files>
              <conditionFlags><flag name="red">On</flag></conditionFlags>
            </plugin>
            <plugin name="Blue">
              <description>blue one</description>
              <files><folder source="opt-blue" destination="textures" /></files>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>
  <conditionalFileInstalls>
    <patterns>
      <pattern>
        <dependencies operator="And">
          <flagDependency flag="red" value="On" />
        </dependencies>
        <files><file source="extras/red-extra.ini" destination="red-extra.ini" /></files>
      </pattern>
    </patterns>
  </conditionalFileInstalls>
</config>"""


@pytest.fixture
def fomod_staging(tmp_path):
    staging = tmp_path / "20260711-000000-cool-mod"
    pay = staging / "payload"
    (pay / "fomod").mkdir(parents=True)
    (pay / "fomod" / "ModuleConfig.xml").write_text(MODULE_XML, encoding="utf-8")
    (pay / "core").mkdir()
    (pay / "core" / "Cool.esp").write_text("TES4")
    (pay / "opt-red").mkdir()
    (pay / "opt-red" / "red.dds").write_text("RED")
    (pay / "opt-blue").mkdir()
    (pay / "opt-blue" / "blue.dds").write_text("BLUE")
    (pay / "extras").mkdir()
    (pay / "extras" / "red-extra.ini").write_text("[x]")
    return staging, pay


def test_parse_tree_shape(fomod_staging):
    _, pay = fomod_staging
    tree = fomod.parse(pay)
    assert tree["moduleName"] == "Cool Mod"
    assert tree["required"][0] == {"kind": "folder", "source": "core", "destination": ""}
    grp = tree["steps"][0]["groups"][0]
    assert grp["type"] == "SelectExactlyOne"
    assert [p["name"] for p in grp["plugins"]] == ["Red", "Blue"]
    assert grp["plugins"][0]["flags"] == {"red": "On"}
    assert tree["conditional"][0]["flags"] == {"red": "On"}


def test_apply_red_materializes_required_pick_and_conditional(fomod_staging):
    staging, pay = fomod_staging
    count = fomod.apply(pay, staging, {"Main::Variant": ["Red"]})
    final = staging / "payload_final"
    assert (final / "Cool.esp").is_file()
    assert (final / "textures" / "red.dds").is_file()
    assert (final / "red-extra.ini").is_file()
    assert not (final / "textures" / "blue.dds").exists()
    assert count == 3


def test_apply_blue_skips_conditional(fomod_staging):
    staging, pay = fomod_staging
    fomod.apply(pay, staging, {"Main::Variant": ["Blue"]})
    final = staging / "payload_final"
    assert (final / "textures" / "blue.dds").is_file()
    assert not (final / "red-extra.ini").exists()


def test_apply_validates_picks(fomod_staging):
    staging, pay = fomod_staging
    with pytest.raises(fomod.FomodError):
        fomod.apply(pay, staging, {"Main::Variant": ["Green"]})
    with pytest.raises(fomod.FomodError):
        fomod.apply(pay, staging, {"Main::Variant": []})  # SelectExactlyOne needs 1


def test_parse_missing_config_raises(tmp_path):
    with pytest.raises(fomod.FomodError):
        fomod.parse(tmp_path)


def test_cli_fomod_print_and_apply(game_env, preset, run_cli, fomod_staging, tmp_path):
    import shutil
    from modkit import state as mstate
    src_staging, src_pay = fomod_staging
    root = Path(preset.STAGING_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    staging = root / "20260711-000000-cool-mod"
    shutil.copytree(src_staging, staging)
    mstate.InstallState.create(str(staging), mod="Cool Mod", game="skyrim",
                               archive=r"C:\dl\Cool Mod-1-1-0.7z",
                               applicable={"fomod": True, "dllvet": False, "esp": True})
    code, out = run_cli("fomod", "--game", "skyrim", "--staging", str(staging))
    assert code == 0
    assert json.loads(out)["moduleName"] == "Cool Mod"
    picks = tmp_path / "picks.json"
    picks.write_text(json.dumps({"Main::Variant": ["Red"]}), encoding="utf-8")
    code, out = run_cli("fomod", "--game", "skyrim", "--staging", str(staging),
                        "--apply", str(picks))
    assert code == 0
    st = mstate.InstallState.load(str(staging))
    assert st.data["stages"]["fomod"]
    assert st.data["vet_results"]["fomod"]["files"] == 3


OPERATOR_XML = """<config xmlns="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>Op Mod</moduleName>
  <installSteps order="Explicit">
    <installStep name="Main">
      <optionalFileGroups order="Explicit">
        <group name="Extras" type="SelectAny">
          <plugins order="Explicit">
            <plugin name="A">
              <description>a</description>
              <conditionFlags><flag name="a">On</flag></conditionFlags>
            </plugin>
            <plugin name="B">
              <description>b</description>
              <conditionFlags><flag name="b">On</flag></conditionFlags>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>
  <conditionalFileInstalls>
    <patterns>
      <pattern>
        <dependencies operator="Or">
          <flagDependency flag="a" value="On" />
          <flagDependency flag="b" value="On" />
        </dependencies>
        <files><file source="extras/or.ini" destination="or.ini" /></files>
      </pattern>
      <pattern>
        <dependencies operator="And">
          <flagDependency flag="a" value="On" />
          <flagDependency flag="b" value="On" />
        </dependencies>
        <files><file source="extras/and.ini" destination="and.ini" /></files>
      </pattern>
      <pattern>
        <dependencies>
          <flagDependency flag="a" value="On" />
          <flagDependency flag="b" value="On" />
        </dependencies>
        <files><file source="extras/default.ini" destination="default.ini" /></files>
      </pattern>
    </patterns>
  </conditionalFileInstalls>
</config>"""


@pytest.fixture
def operator_staging(tmp_path):
    staging = tmp_path / "20260711-000000-op-mod"
    pay = staging / "payload"
    (pay / "fomod").mkdir(parents=True)
    (pay / "fomod" / "ModuleConfig.xml").write_text(OPERATOR_XML, encoding="utf-8")
    (pay / "extras").mkdir()
    for name in ("or.ini", "and.ini", "default.ini"):
        (pay / "extras" / name).write_text("[x]")
    return staging, pay


def test_parse_records_dependency_operator(operator_staging):
    _, pay = operator_staging
    ops = [c["operator"] for c in fomod.parse(pay)["conditional"]]
    assert ops == ["Or", "And", "And"]  # missing operator defaults to And


def test_apply_or_pattern_installs_when_one_flag_matches(operator_staging):
    staging, pay = operator_staging
    fomod.apply(pay, staging, {"Main::Extras": ["A"]})
    final = staging / "payload_final"
    assert (final / "or.ini").is_file()
    assert not (final / "and.ini").exists()
    assert not (final / "default.ini").exists()  # missing operator acts as And


def test_apply_or_pattern_skips_when_no_flag_matches(operator_staging):
    staging, pay = operator_staging
    fomod.apply(pay, staging, {"Main::Extras": []})
    final = staging / "payload_final"
    assert not (final / "or.ini").exists()
    assert not (final / "and.ini").exists()
    assert not (final / "default.ini").exists()


def test_apply_and_pattern_needs_all_flags(operator_staging):
    staging, pay = operator_staging
    fomod.apply(pay, staging, {"Main::Extras": ["A", "B"]})
    final = staging / "payload_final"
    assert (final / "or.ini").is_file()
    assert (final / "and.ini").is_file()
    assert (final / "default.ini").is_file()


def test_parse_dependency_operator_case_insensitive(operator_staging):
    _, pay = operator_staging
    cfg = pay / "fomod" / "ModuleConfig.xml"
    cfg.write_text(OPERATOR_XML.replace('operator="Or"', 'operator="OR"'), encoding="utf-8")
    assert fomod.parse(pay)["conditional"][0]["operator"] == "Or"


SAME_FLAG_OR_XML = """<config xmlns="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>Body Mod</moduleName>
  <installSteps order="Explicit">
    <installStep name="Main">
      <optionalFileGroups order="Explicit">
        <group name="Body" type="SelectExactlyOne">
          <plugins order="Explicit">
            <plugin name="CBBE">
              <description>c</description>
              <conditionFlags><flag name="body">CBBE</flag></conditionFlags>
            </plugin>
            <plugin name="3BA">
              <description>t</description>
              <conditionFlags><flag name="body">3BA</flag></conditionFlags>
            </plugin>
            <plugin name="UNP">
              <description>u</description>
              <conditionFlags><flag name="body">UNP</flag></conditionFlags>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>
  <conditionalFileInstalls>
    <patterns>
      <pattern>
        <dependencies operator="{op}">
          <flagDependency flag="body" value="CBBE" />
          <flagDependency flag="body" value="3BA" />
        </dependencies>
        <files><file source="extras/cbbe_family.ini" destination="cbbe_family.ini" /></files>
      </pattern>
    </patterns>
  </conditionalFileInstalls>
</config>"""


@pytest.mark.parametrize("op", ["Or", " Or "])
@pytest.mark.parametrize("pick,installed", [("CBBE", True), ("3BA", True),
                                            ("UNP", False)])
def test_apply_or_over_one_flag_with_two_values(tmp_path, op, pick, installed):
    """The common Or idiom -- one flag, several accepted values -- must
    install for any listed value, not only the last one parsed."""
    staging = tmp_path / "20260711-000000-body-mod"
    pay = staging / "payload"
    (pay / "fomod").mkdir(parents=True)
    (pay / "fomod" / "ModuleConfig.xml").write_text(
        SAME_FLAG_OR_XML.replace("{op}", op), encoding="utf-8")
    (pay / "extras").mkdir()
    (pay / "extras" / "cbbe_family.ini").write_text("[x]")
    fomod.apply(pay, staging, {"Main::Body": [pick]})
    assert (staging / "payload_final" / "cbbe_family.ini").is_file() == installed


def _at_least_one_tree():
    plugin = lambda n: {"name": n, "description": "", "files": [], "flags": {}}
    return {"steps": [{"name": "Main", "groups": [
        {"name": "Pick", "type": "SelectAtLeastOne",
         "plugins": [plugin("A"), plugin("B")]}]}]}


def test_select_at_least_one_rejects_zero_picks():
    tree = _at_least_one_tree()
    with pytest.raises(fomod.FomodError):
        fomod.selected_plugins(tree, {"Main::Pick": []})
    with pytest.raises(fomod.FomodError):
        fomod.selected_plugins(tree, {})


def test_select_at_least_one_accepts_one_or_more_picks():
    tree = _at_least_one_tree()
    assert [p["name"] for p in fomod.selected_plugins(tree, {"Main::Pick": ["A"]})] == ["A"]
    assert [p["name"] for p in
            fomod.selected_plugins(tree, {"Main::Pick": ["A", "B"]})] == ["A", "B"]


NESTED_XML = """<config xmlns="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>Nested Mod</moduleName>
  <installSteps order="Explicit">
    <installStep name="Main">
      <optionalFileGroups order="Explicit">
        <group name="Flags" type="SelectAny">
          <plugins order="Explicit">
            <plugin name="X">
              <description>x</description>
              <conditionFlags><flag name="x">1</flag></conditionFlags>
            </plugin>
            <plugin name="A">
              <description>a</description>
              <conditionFlags><flag name="a">1</flag></conditionFlags>
            </plugin>
            <plugin name="B">
              <description>b</description>
              <conditionFlags><flag name="b">1</flag></conditionFlags>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>
  <conditionalFileInstalls>
    <patterns>
      <pattern>
        {deps}
        <files><file source="extras/c.txt" destination="c.txt" /></files>
      </pattern>
    </patterns>
  </conditionalFileInstalls>
</config>"""

AND_X_OR_AB = """<dependencies operator="And">
          <flagDependency flag="x" value="1" />
          <dependencies operator="Or">
            <flagDependency flag="a" value="1" />
            <flagDependency flag="b" value="1" />
          </dependencies>
        </dependencies>"""

OR_X_AND_AB = """<dependencies operator="Or">
          <flagDependency flag="x" value="1" />
          <dependencies operator="And">
            <flagDependency flag="a" value="1" />
            <flagDependency flag="b" value="1" />
          </dependencies>
        </dependencies>"""


def _nested_staging(tmp_path, deps):
    staging = tmp_path / "20260711-000000-nested-mod"
    pay = staging / "payload"
    (pay / "fomod").mkdir(parents=True)
    (pay / "fomod" / "ModuleConfig.xml").write_text(
        NESTED_XML.replace("{deps}", deps), encoding="utf-8")
    (pay / "extras").mkdir()
    (pay / "extras" / "c.txt").write_text("c")
    return staging, pay


def test_apply_nested_or_inside_and_installs(tmp_path):
    """Issue #3: And(x, Or(a, b)) with x=1, a=1 must install."""
    staging, pay = _nested_staging(tmp_path, AND_X_OR_AB)
    count = fomod.apply(pay, staging, {"Main::Flags": ["X", "A"]})
    assert (staging / "payload_final" / "c.txt").is_file()
    assert count == 1


def test_apply_nested_or_inside_and_needs_one_of_group(tmp_path):
    staging, pay = _nested_staging(tmp_path, AND_X_OR_AB)
    count = fomod.apply(pay, staging, {"Main::Flags": ["X"]})
    assert not (staging / "payload_final" / "c.txt").exists()
    assert count == 0


@pytest.mark.parametrize("picks,installed", [(["A"], False), (["A", "B"], True),
                                             (["X"], True), ([], False)])
def test_apply_nested_and_inside_or(tmp_path, picks, installed):
    staging, pay = _nested_staging(tmp_path, OR_X_AND_AB)
    fomod.apply(pay, staging, {"Main::Flags": picks})
    assert (staging / "payload_final" / "c.txt").is_file() == installed


def test_parse_nested_keeps_flat_flags_and_tree(tmp_path):
    _, pay = _nested_staging(tmp_path, AND_X_OR_AB)
    entry = fomod.parse(pay)["conditional"][0]
    assert entry["operator"] == "And"
    assert entry["deps"] == [("x", "1"), ("a", "1"), ("b", "1")]
    assert entry["flags"] == {"x": "1", "a": "1", "b": "1"}
    assert entry["cond"] == ("And", [("x", "1"), ("Or", [("a", "1"), ("b", "1")])])


def test_parse_nested_group_without_flags_is_dropped(tmp_path):
    deps = """<dependencies operator="And">
          <flagDependency flag="x" value="1" />
          <dependencies operator="Or">
            <fileDependency file="Skyrim.esm" state="Active" />
          </dependencies>
        </dependencies>"""
    staging, pay = _nested_staging(tmp_path, deps)
    assert fomod.parse(pay)["conditional"][0]["cond"] == ("And", [("x", "1")])
    fomod.apply(pay, staging, {"Main::Flags": ["X"]})
    assert (staging / "payload_final" / "c.txt").is_file()


def test_apply_pattern_with_no_flags_anywhere_installs_nothing(tmp_path):
    deps = """<dependencies operator="Or">
          <dependencies operator="And">
            <fileDependency file="Skyrim.esm" state="Active" />
          </dependencies>
        </dependencies>"""
    staging, pay = _nested_staging(tmp_path, deps)
    fomod.apply(pay, staging, {"Main::Flags": ["X", "A", "B"]})
    assert not (staging / "payload_final" / "c.txt").exists()


UNSET_FLAG_XML = """<config xmlns="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>Unset Flag Mod</moduleName>
  {steps}
  <conditionalFileInstalls>
    <patterns>
      <pattern>
        {deps}
        <files><file source="a.esp" destination="a.esp" /></files>
      </pattern>
    </patterns>
  </conditionalFileInstalls>
</config>"""

BODY_STEP = """<installSteps order="Explicit">
    <installStep name="Main">
      <optionalFileGroups order="Explicit">
        <group name="Body" type="SelectAny">
          <plugins order="Explicit">
            <plugin name="CBBE">
              <description>c</description>
              <conditionFlags><flag name="body">CBBE</flag></conditionFlags>
            </plugin>
            <plugin name="Other">
              <description>o</description>
              <conditionFlags><flag name="other">1</flag></conditionFlags>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>"""

BODY_UNSET = """<dependencies>
          <flagDependency flag="body" value="" />
        </dependencies>"""

BODY_UNSET_IN_OR = """<dependencies operator="And">
          <dependencies operator="Or">
            <flagDependency flag="body" value="" />
            <flagDependency flag="body" value="UNP" />
          </dependencies>
        </dependencies>"""


def _unset_staging(tmp_path, deps=BODY_UNSET, steps=""):
    stg = tmp_path / "20260711-000000-unset-mod"
    p = stg / "payload"
    (p / "fomod").mkdir(parents=True)
    (p / "fomod" / "ModuleConfig.xml").write_text(
        UNSET_FLAG_XML.replace("{steps}", steps).replace("{deps}", deps),
        encoding="utf-8")
    (p / "a.esp").write_text("TES4")
    return stg, p


def test_apply_unset_flag_matches_empty_value(tmp_path):
    """Issue #4: FOMOD treats a flag no plugin set as "", so
    <flagDependency flag="body" value=""/> matches with no plugins."""
    stg, p = _unset_staging(tmp_path)
    assert fomod.apply(p, stg, {}) == 1
    assert (stg / "payload_final" / "a.esp").is_file()


def test_apply_set_flag_does_not_match_empty_value(tmp_path):
    stg, p = _unset_staging(tmp_path, steps=BODY_STEP)
    assert fomod.apply(p, stg, {"Main::Body": ["CBBE"]}) == 0
    assert not (stg / "payload_final" / "a.esp").exists()


@pytest.mark.parametrize("picks,installed", [([], True), (["Other"], True),
                                             (["CBBE"], False)])
def test_apply_unset_flag_matches_empty_value_in_nested_or(tmp_path, picks,
                                                           installed):
    stg, p = _unset_staging(tmp_path, deps=BODY_UNSET_IN_OR, steps=BODY_STEP)
    fomod.apply(p, stg, {"Main::Body": picks})
    assert (stg / "payload_final" / "a.esp").is_file() == installed


@pytest.mark.parametrize("picks,installed", [([], True), (["Other"], True),
                                             (["CBBE"], False)])
def test_apply_unset_flag_matches_empty_value_flat_fallback(tmp_path, monkeypatch,
                                                            picks, installed):
    """An entry without "cond" (a hand-built or older tree) takes apply()'s
    flat deps path; it must treat an unset flag as "" too."""
    stg, p = _unset_staging(tmp_path, steps=BODY_STEP)
    real_parse = fomod.parse

    def parse_without_cond(payload_dir):
        tree = real_parse(payload_dir)
        for entry in tree["conditional"]:
            entry.pop("cond", None)
        return tree

    monkeypatch.setattr(fomod, "parse", parse_without_cond)
    fomod.apply(p, stg, {"Main::Body": picks})
    assert (stg / "payload_final" / "a.esp").is_file() == installed
