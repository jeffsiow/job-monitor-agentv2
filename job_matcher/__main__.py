"""python -m job_matcher [run | eval | prune-cache]"""
import argparse

from .cache import load_cache, prune_junk, save_cache
from .config import Paths


def main(argv=None):
    parser = argparse.ArgumentParser(prog="job_matcher", description="Daily Job Matcher")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="fetch, score and write the dashboard (default)")
    sub.add_parser("eval", help="measure how well scoring separates jobs you pursued from ones you dismissed")
    sub.add_parser("prune-cache", help="remove junk entries (e.g. 'Read More') from jobs_cache.json")
    args = parser.parse_args(argv)

    if args.command == "eval":
        from .evaluate import run_eval
        run_eval()
    elif args.command == "prune-cache":
        paths = Paths()
        cache = load_cache(paths.cache)
        n = prune_junk(cache)
        save_cache(paths.cache, cache)
        print("Removed " + str(n) + " junk entries; " + str(len(cache)) + " remain.")
    else:
        from .pipeline import run
        run()


if __name__ == "__main__":
    main()
