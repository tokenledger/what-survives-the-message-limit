"""Report whether a Hugging Face dataset repo is private, and how many files it holds.

usage: python release/hf_status.py USER/NAME       # or: make hf-status HF_REPO=USER/NAME

Exit status: 0 private, 1 public, 2 missing, 3 not readable / not logged in. `make hf-push`
creates the repo private; this is the check that it really is.
"""
import sys


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    repo = sys.argv[1]

    try:
        from huggingface_hub import HfApi
        from huggingface_hub.errors import (GatedRepoError, HfHubHTTPError,
                                            RepositoryNotFoundError)
    except ImportError:
        sys.exit("huggingface_hub is not installed: pip install huggingface_hub")

    try:
        info = HfApi().dataset_info(repo, files_metadata=False)
    except RepositoryNotFoundError:
        print(f"repo:    {repo}\nstatus:  does not exist, or your token cannot see it")
        print("\nIf you have not uploaded yet, that is expected:")
        print(f"  make hf-push HF_REPO={repo}")
        return 2
    except GatedRepoError:
        print(f"repo:    {repo}\nstatus:  gated -- exists, but access is restricted")
        return 3
    except HfHubHTTPError as e:
        print(f"repo:    {repo}\nstatus:  could not read ({e.__class__.__name__})")
        print("\nAre you logged in?  hf auth login")
        return 3

    print(f"repo:    {repo}")
    print(f"private: {info.private}")
    print(f"files:   {len(info.siblings or [])}")
    if info.last_modified:
        print(f"updated: {info.last_modified:%Y-%m-%d %H:%M}")
    print(f"url:     https://huggingface.co/datasets/{repo}")

    if info.private:
        print("\nOK: private.")
        return 0
    print("\nWARNING: this dataset is PUBLIC and world-readable.")
    print("If that was not intended, close it now:")
    print(f"  make hf-private HF_REPO={repo}")
    print("Note that anything already fetched or indexed stays out there.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
