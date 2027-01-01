"""Read only public filing prose, or append a Korean review of a verified passage."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--symbols",nargs="+")
    cli.add_argument("--regulator",choices=["DART","SEC"])
    cli.add_argument("--annual",action="store_true")
    cli.add_argument("--limit",type=int,choices=range(1,41),default=8)
    cli.add_argument("--accession")
    cli.add_argument("--term")
    cli.add_argument("--save",action="store_true",help="Read a UTF-8 JSON array of drafts on stdin")
    opts=vars(cli.parse_args())
    if opts.pop("save"):
        drafts=json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        if not drafts:
            cli.error("empty review request")
        opts={"drafts":drafts}
    opts["action"]="public_review"
    home=Path(os.environ["LOCALAPPDATA"])/"Tuna Farm/Filings"
    file=Path(__file__).with_name("compose.yaml")
    proc=subprocess.run(["docker","compose","-f",str(file),"run","--rm","--no-deps","-T","tool"],
                        env=dict(os.environ,FILINGS_HOME=home.as_posix()),
                        input=json.dumps(opts).encode(),check=True,capture_output=False,stdout=subprocess.PIPE)
    sys.stdout.buffer.write(proc.stdout)


if __name__=="__main__":
    main()
