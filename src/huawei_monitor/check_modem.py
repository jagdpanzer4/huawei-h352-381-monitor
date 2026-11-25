import os
import re

from huawei_monitor.modem import ModemReader

# huawei-lte-api documents DeviceName as the product name (e.g. B310s-22).
_MODEL_FIELDS = {"devicename", "model", "devicemodel", "productname", "productmodel"}


def _detected_model(metrics: dict[str, str | int | float | bool | None]) -> str:
    models: dict[str, str] = {}
    for key, value in metrics.items():
        if not key.startswith("device.information.") or not isinstance(value, str):
            continue
        field = "".join(
            character
            for character in key.removeprefix("device.information.").casefold()
            if character.isalnum()
        )
        if field in _MODEL_FIELDS:
            if "\n" in value or "\r" in value:
                return "unknown"
            model = value.strip()
            if not model:
                continue
            normalized = _normalize_model_identifier(model)
            if normalized:
                models.setdefault(normalized, model)
    if len(models) != 1:
        return "unknown"
    return next(iter(models.values()))


def _normalize_model_identifier(value: str) -> str:
    return re.sub(r"[\s-]+", "", value.casefold())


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
    model_matches = _normalize_model_identifier(model) == "h352381"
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
    return 1 if not model_matches or not snapshot.metrics or has_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
