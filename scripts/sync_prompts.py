"""
Push every prompts/**/*.jinja file to Langfuse as a versioned text prompt.

    python -m scripts.sync_prompts            # push changed prompts, label them `production`
    python -m scripts.sync_prompts --dry-run  # only show what would change
    python -m scripts.sync_prompts --label staging

A new Langfuse version is created only when the file differs from the version
that currently has the label, so running it twice is safe.
"""
import argparse
import subprocess

from helper.llm.prompts import PROMPTS_DIR, langfuse_name
from helper.observability import flush, get_langfuse
from helper.settings import settings


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", default=settings.langfuse_prompt_label)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    client = get_langfuse()
    if client is None:
        raise SystemExit("Langfuse is not configured: set LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_HOST in .env")

    sha = git_sha()
    for path in sorted(PROMPTS_DIR.rglob("*.jinja")):
        rel = path.relative_to(PROMPTS_DIR).as_posix()
        name = langfuse_name(rel)
        text = path.read_text(encoding="utf-8")

        try:
            current = client.get_prompt(name, type="text", label=args.label, cache_ttl_seconds=0)
            if current.prompt == text:
                print(f"  same     {name} (v{current.version})")
                continue
            status = "changed"
        except Exception:
            status = "new"

        if args.dry_run:
            print(f"  {status:8} {name} (dry run)")
            continue
        created = client.create_prompt(
            name=name, prompt=text, type="text", labels=[args.label],
            tags=[rel.split("/")[0]], commit_message=f"sync from repo @ {sha}",
        )
        print(f"  {status:8} {name} -> v{created.version} [{args.label}]")

    flush()


if __name__ == "__main__":
    main()
