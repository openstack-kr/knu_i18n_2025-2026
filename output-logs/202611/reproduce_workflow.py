"""Generate mock evidence using the real local pipeline on Linux or WSL."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

import polib

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "local"
OUTPUT = ROOT / "output"
OUTPUT.mkdir(exist_ok=True)
results = []

for label, languages in [
    ("trimmed-string", "  ko_KR  "),
    ("single-item-list", ["ko_KR"]),
    ("multiple-languages", ["ko_KR", "ja"]),
]:
    scratch = (
        ROOT / "workspace/verification" / (label + "-" + uuid.uuid4().hex[:8]))
    src = scratch / "src"
    src.mkdir(parents=True)
    for file in (LOCAL / "src").glob("*.py"):
        (src / file.name).write_text(
            file.read_text(encoding="utf-8"), encoding="utf-8")
    script = scratch / "local.sh"
    script.write_text(
        (LOCAL / "scripts/local.sh").read_text(encoding="utf-8"),
        encoding="utf-8")
    bin_dir = scratch / "bin"
    bin_dir.mkdir()
    launcher = scratch / "mock_translation.py"
    launcher.write_text(
        "import sys,types,runpy\n"
        "from pathlib import Path\n"
        "sys.path.insert(0,str(Path.cwd()/'src'))\n"
        "cm=types.ModuleType('commercial_llm')\n"
        "cm.call_claude_chat=cm.call_gemini_chat=cm.call_openai_chat=None\n"
        "sys.modules['commercial_llm']=cm\n"
        "import ollama,utils\n"
        "utils.load_glossary=lambda *a,**k:{}\n"
        "utils.load_fixed_examples=lambda *a,**k:[]\n"
        "ollama.chat=lambda **k:"
        "{'message':{'content':'[\"AI translated\"]'}}\n"
        "sys.argv=['translate.py',*sys.argv[1:]]\n"
        "runpy.run_path('src/translate.py',run_name='__main__')\n",
        encoding="utf-8")
    python_shim = bin_dir / "python"
    python_shim.write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "src/translate.py" ]; then\n'
        '  shift\n'
        f'  exec "{sys.executable}" "{launcher}" "$@"\n'
        'fi\n'
        f'exec "{sys.executable}" "$@"\n', encoding="utf-8")
    ollama_shim = bin_dir / "ollama"
    ollama_shim.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$OLLAMA_TEST_LOG"\n',
        encoding="utf-8")
    python_shim.chmod(0o755)
    ollama_shim.chmod(0o755)

    config = scratch / "settings ' sample.yaml"
    config.write_text(json.dumps({
        "target_file": "test.po", "languages": languages,
        "llm": {"model": "mock", "mode": "ollama", "workers": 1,
                "start": 0, "end": -1, "batch_size": 5},
        "examples": {"example_url": "", "example_file": "example.po"}
    }), encoding="utf-8")
    source = scratch / "data/target/ko_KR/test.po"
    source.parent.mkdir(parents=True)
    po = polib.POFile()
    po.metadata = {"Content-Type": "text/plain; charset=UTF-8",
                   "Language": "ko_KR"}
    po.extend([
        polib.POEntry(msgid="New", msgstr=""),
        polib.POEntry(msgid="Existing", msgstr="Human reviewed")])
    po.save(str(source))
    marker = scratch / "ollama-calls.txt"
    env = {
        **os.environ,
        "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
        "OLLAMA_TEST_LOG": str(marker),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.run(
        ["bash", str(script), str(config)], cwd=scratch, env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=60)
    record = {"case": label, "shell_exit": proc.returncode,
              "stdout": proc.stdout, "stderr": proc.stderr}
    if label == "multiple-languages":
        assert proc.returncode != 0, record
        assert "exactly one language" in proc.stderr, record
        assert not marker.exists(), "Invalid config triggered model pull"
        assert not (scratch / "pot").exists(), "Invalid config created POT"
        record["rejected_before_model_pull"] = True
    else:
        assert proc.returncode == 0, record
        assert marker.read_text().strip() == "pull mock"
        translated = polib.pofile(str(scratch / "po/mock/ko_KR/test.po"))
        assert translated.find("New").msgstr == "AI translated"
        merged = subprocess.run(
            [sys.executable, "src/merge_po.py", "--config", str(config)],
            cwd=scratch, env=env, capture_output=True, text=True,
            encoding="utf-8", timeout=60)
        assert merged.returncode == 0, merged.stderr
        merged_path = scratch / "data/result/ko_KR/test.po"
        output = polib.pofile(str(merged_path))
        assert output.find("New").msgstr == "AI translated"
        assert output.find("Existing").msgstr == "Human reviewed"
        record.update(
            merge_exit=merged.returncode, merged_language="ko_KR",
            human_translation_preserved=True)
        if label == "single-item-list":
            examples = OUTPUT / "examples"
            examples.mkdir(exist_ok=True)
            for original, name in [
                (config, "config.yaml"), (source, "source.po"),
                (scratch / "pot/test.pot", "remaining.pot"),
                (scratch / "po/mock/ko_KR/test.po", "ai.po"),
                (merged_path, "merged.po"),
            ]:
                shutil.copyfile(original, examples / name)
    record["status"] = "PASS"
    results.append(record)
    print(label, "PASS", flush=True)

serialized = json.dumps(results, ensure_ascii=False, indent=2)
(OUTPUT / "workflow-results.json").write_text(
    serialized.replace(str(ROOT), "<repo>"), encoding="utf-8")
