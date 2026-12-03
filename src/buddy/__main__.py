from buddy.interfaces.cli import main

# The guard matters: the STT worker is started with multiprocessing "spawn" on Windows,
# which re-imports this module in the child. Unguarded, the child would run the CLI again.
if __name__ == "__main__":
    raise SystemExit(main())
