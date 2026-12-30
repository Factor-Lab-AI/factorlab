"""Worker for a single explicitly requested local collector."""
import json
import os
import sys

from tempfile import TemporaryFile
from shutil import copyfileobj

from .output import validate
from .schema import CollectorError, canonical


def main():
    root, request, result, ready = map(int, sys.argv[1:])
    os.set_inheritable(ready, False)
    os.fchdir(root)
    os.close(root)
    with os.fdopen(request, "rb") as stream:
        job = json.load(stream)
    if os.read(ready, 1) != b"1":
        return
    filename = os.path.join(os.getcwd(), job["script_path"])
    namespace = {"__name__": "__collector__", "__file__": filename}
    exec(compile(job["script"], filename, "exec"), namespace)
    rows = namespace["collect"]()
    with os.fdopen(result, "wb") as stream:
        with TemporaryFile() as staging:
            try:
                validate(job["spec"], rows, stream=staging)
            except CollectorError as error:
                stream.write(canonical(str(error)))
            else:
                staging.seek(0)
                copyfileobj(staging, stream)
    os.write(ready, b"1")


if __name__ == "__main__":
    main()
