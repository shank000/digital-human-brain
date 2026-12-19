"""Package source, public assets and the catalogued singing takes. No runtime data."""
import hashlib
import json
import re
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
FILES = (
    ".gitignore", ".gitattributes", "README.md", "GUIDE.md", "启动数字人.bat", "关闭数字人.bat", "run.py", "requirements.txt",
    "requirements-dev.txt", "package.json", "package-lock.json", "pytest.ini",
    "harness/package.json", "harness/package-lock.json", "harness/context.mjs","harness/growth.mjs","harness/section-match.mjs","harness/mnemon-auto.mjs","harness/SOUL.md","harness/FIRST_BEAT.md","harness/personality.json","harness/sdk/pyproject.toml",
    "harness/sdk/README.md", "harness/sdk/LICENSE.txt",
    "digitalhuman/live_voice_policy.txt", "digitalhuman/colloquial.json", "digitalhuman/digitalhuman.dsh.yml", "digitalhuman/expression.dsh.yml", "digitalhuman/recordings/inbetween.json", "digitalhuman/recordings/inbetween.flac", "digitalhuman/recordings/lingxin.flac", "digitalhuman/recordings/lingxin.json", "digitalhuman/recordings/intonation.flac", "digitalhuman/recordings/intonation.json", "digitalhuman/recordings/vowels.flac", "digitalhuman/recordings/soft.flac", "digitalhuman/recordings/songbook.json", "digitalhuman/recordings/songprints.json", "digitalhuman/recordings/index.json", "skills/sources.json", "web/assets/digitalhuman-hands.png", "web/assets/lingxin-demo.wav",
)
PATTERNS = (
    "docs/0[0-5]-*.md","docs/img/*.jpg","docs/img/digitalhuman-agent-harness.svg",
    "scripts/audition_qwen_duplex.html","scripts/audition_qwen_turn_policy.txt",
    "harness/sdk/src/deepseek_harness/*.py",
    "skills/*/SKILL.md","skills/sideways-joke/examples.json","licenses/*.txt","mobile/**/*.java","mobile/**/*.xml",
    "digitalhuman/*.py", "scripts/*.py", "scripts/*.js", "scripts/*.mjs", "tests/*.mjs",
    "tests/test_*.py", "web/*.html", "web/*.css", "web/*.js", "web/*.svg", "web/THIRD-PARTY.txt",
    "web/manifest.webmanifest","web/assets/app-*.png","deploy/Caddyfile.mobile","docs/手机版与远程部署.md",
    "web/assets/*.obj","web/assets/phone-breath.json","web/assets/thought-voice.json","web/assets/digitalhuman*.webp","web/assets/rain-studio.webp","web/assets/rain-preview.webp","web/assets/studio-wide.webp","web/assets/studio-preview.webp","web/assets/room.webp","web/assets/digitalhuman.png","web/assets/digitalhuman-ginkgo.png",
    "web/assets/room.png","web/assets/rain-studio.png","web/assets/studio-wide.png","web/assets/phone-hand.png","web/assets/LICENSE*.txt", "web/assets/motion.json",
    "docs/全双工语音试用.md","docs/环境心智与行动.md","docs/调研与设计.md","docs/心智与情绪研究.md","docs/记忆情感与主动交互.md","docs/空间引擎接入.md","docs/来源与许可.md","docs/美术生成记录.md",
    "docs/云端*.md","docs/云端*.jpg","docs/云端*.json",
)


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def archive(name, items):
    output = DIST/name
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        file = Path(tmp)/name
        with ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
            for path in sorted(set(items)):
                if not path.resolve().is_relative_to(ROOT) or path.is_symlink():
                    raise ValueError(f"禁止打包外部路径 {path}")
                z.write(path, path.relative_to(ROOT).as_posix())
        with ZipFile(file) as z:
            fault = z.testzip()
            if fault:
                raise ValueError(f"{fault} 校验失败")
            print(name, len(z.namelist()), "个文件", round(file.stat().st_size/2**20,2), "MiB",flush=True)
        sha = digest(file)
        file.replace(output)
        (DIST/(name+".sha256")).write_text(f"{sha}  {name}\n",encoding="utf-8")


if __name__=="__main__":
    DIST.mkdir(exist_ok=True)
    src=[ROOT/p for p in FILES]+[p for pattern in PATTERNS for p in ROOT.glob(pattern)]
    # Only include named third-party cues, never a loose WAV from a test or recording.
    sound_credits=(ROOT/"licenses"/"FSD50K.txt").read_text("utf8")
    sounds=re.findall(r"^([a-z-]+\.wav)\s+/",sound_credits,re.M)
    if len(set(sounds))!=10:
        raise ValueError("核对动作音频清单和来源")
    src.extend(ROOT/"web"/"assets"/"breath"/cue for cue in sounds)
    recordings=ROOT/"digitalhuman"/"recordings"
    for entry in json.loads((recordings/"index.json").read_text("utf8")):
        if not re.fullmatch("[a-z0-9-]+",entry["id"]):
            raise ValueError("曲库编号不合法")
        src.append(recordings/(entry["id"]+".flac"))
    archive("数字人-数字人大脑-源码.zip",src)
