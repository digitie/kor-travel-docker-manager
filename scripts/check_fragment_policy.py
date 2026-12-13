from assemble_fragments import policy

if __name__ == "__main__":
    import sys

    policy(sys.argv[1] if len(sys.argv) > 1 else "origin/main")
