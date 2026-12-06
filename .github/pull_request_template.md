## Summary

<!-- What changes and why. -->

## Type

- [ ] Bug fix
- [ ] Feature
- [ ] Documentation
- [ ] Lab / tests only

## Verification

- [ ] `make lint scan-secrets`
- [ ] `make test` (async)
- [ ] `make test` (MODE=file)
- [ ] `make test-all` (required for GatewayScript / DataPower object / Fluent Bit changes); `tests/results/SUMMARY.md` attached

## Checklist

- [ ] No secrets, real hostnames or IP addresses added
- [ ] Live path still makes no blocking network call; all paths fail open
- [ ] `CHANGELOG.md` and affected docs updated
