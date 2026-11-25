import os

from huawei_monitor.modem import ModemReader


def _detected_model(metrics: dict[str, str | int | float | bool | None]) -> str:
    information = {
        key.removeprefix("device.information."): value
        for key, value in metrics.items()
        if key.startswith("device.information.")
    }
    for name, value in information.items():
        if isinstance(value, str) and "h352-381" in value.casefold():
            return value.splitlines()[0]
    for name, value in information.items():
        if any(token in name.casefold() for token in ("model", "devicename")):
            if isinstance(value, (str, int, float)):
                return str(value).splitlines()[0]
    return "unknown"


def main() -> int:
    url = os.environ.get("MODEM_URL", "").strip()
    if not url:
        print(
            "MODEM_URL is required in the process environment; "
            "no modem connection was attempted."
        )
        return 2

    try:
        snapshot = ModemReader(
            url,
            os.environ.get("MODEM_USERNAME", ""),
            os.environ.get("MODEM_PASSWORD", ""),
        ).read()
    except Exception:
        print("Modem check failed: probe failed")
        return 1

    model = _detected_model(snapshot.metrics)
    model_matches = "h352-381" in model.casefold()
    has_errors = bool(snapshot.read_errors)
    if model_matches and not has_errors:
        compatibility = "CONFIRMED for the returned read-only fields"
    elif model_matches:
        compatibility = "PARTIAL; inspect sanitized read errors"
    else:
        compatibility = "UNVERIFIED; H352-381 model was not identified"

    print(f"Detected model: {model}")
    print(f"H352-381 compatibility: {compatibility}")
    print("Supported metrics:")
    if snapshot.metrics:
        for name in sorted(snapshot.metrics):
            print(f"- {name}")
    else:
        print("- none")
    if snapshot.read_errors:
        print("Read errors:")
        for group, error in sorted(snapshot.read_errors.items()):
            print(f"- {group}: {error}")
    return 1 if not snapshot.metrics or has_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
