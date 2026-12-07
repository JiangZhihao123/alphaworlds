"""Image entry point, executed exclusively by runsc. Its output is always untrusted."""

import hashlib
import json
import signal
import sys

import polars as pl


def emit(message):
    sys.stdout.write(json.dumps(message, separators=(",", ":"), allow_nan=False) + "\n")
    sys.stdout.flush()


def main():
    emit({"ready": True})
    request = json.loads(sys.stdin.buffer.readline(2 * 1024 * 1024))
    source = request["source"].encode("utf-8")
    digest = hashlib.sha256(source).hexdigest()
    if digest != request["sha256"] or len(source) > 256 * 1024:
        raise ValueError
    schema = {}
    for col in request["columns"]:
        if col in ("row_id", "asset_id"):
            schema[col] = pl.String
        elif col == "timestamp":
            schema[col] = pl.Datetime(request["time_unit"], "UTC")
        else:
            schema[col] = pl.Float64
    # This is not a security boundary. runsc and the outer VM enforce isolation.
    namespace = {"__name__": "submission"}
    exec(compile(source, "<submission>", "exec"), namespace)
    predict = namespace["predict"]
    emit({"loaded": digest})
    history = pl.DataFrame(schema=schema)
    for line in sys.stdin.buffer:
        current = pl.DataFrame(json.loads(line), schema=schema, orient="row")
        history.extend(current)
        result = predict(history.clone())
        if (not isinstance(result, pl.DataFrame) or set(result.columns) != {"row_id", "score"}
                or result.schema["row_id"] != pl.String or not result.schema["score"].is_numeric()):
            raise ValueError
        if result.height != current.height:
            if result.height != history.height:
                raise ValueError
            result = result.filter(pl.col("row_id").is_in(current["row_id"].to_list()))
        emit(result.select("row_id", "score").rows())


if __name__ == "__main__":
    # A closed broker pipe terminates this process immediately.
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    try:
        main()
    except MemoryError:
        sys.exit(72)
    except BaseException:
        sys.exit(65)
