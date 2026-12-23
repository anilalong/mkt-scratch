"""Regenerate the preview copies of the eng agent files (packs/eng/tests/agents/).

    python3 -m tests.packs_eng.regen_agents          write the previews
    python3 -m tests.packs_eng.regen_agents --check  exit 1 when a preview differs

The previews are what eng/core/gen_agents.sh writes into .claude/agents/ of the code repository
from packs/eng/design/spec.json. tests/packs_eng/test_eng_generator.py keeps them equal. Owner
tool for the template: run it after a change to the spec or the generator, and review the diff.
"""

import os
import sys

from tests.packs_eng import support


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    check = argv == ["--check"]
    if argv and not check:
        sys.stderr.write("usage: python3 -m tests.packs_eng.regen_agents [--check]\n")
        return 2
    agents = support.generated_agents()
    drift = []
    for aid, data in sorted(agents.items()):
        path = os.path.join(support.PREVIEW_DIR, aid + ".md")
        try:
            with open(path, "rb") as f:
                same = f.read() == data
        except OSError:
            same = False
        if same:
            continue
        drift.append(path)
        if not check:
            os.makedirs(support.PREVIEW_DIR, exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            print("wrote " + os.path.relpath(path, support.ROOT))
    if check and drift:
        for p in drift:
            print("differs: " + os.path.relpath(p, support.ROOT))
        return 1
    print("%d agent preview(s) %s" % (len(agents), "match" if not drift or not check else "differ"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
