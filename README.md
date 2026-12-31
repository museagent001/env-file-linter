# env-file-linter

Static checker for `.env` files. Finds the mistakes that make an app
silently read the wrong config — before the app starts with it.

`.env` 文件静态检查工具：在应用启动之前，找出会让它悄悄读错配置的错误。

## What it checks / 检查内容

- **keys**: duplicate keys (later value wins silently), invalid key names,
  keys not in `UPPER_SNAKE_CASE`
- **values**: empty values, unquoted values with spaces or `#`, unclosed
  quotes, trailing whitespace
- **references**: `${VAR}` pointing at a variable never defined in the file
- **file**: CRLF line endings, UTF-8 BOM at the start
- **secrets**: values that look like real credentials (AWS keys, GitHub
  tokens, OpenAI-style keys, Slack tokens) — a warning not to commit the file

## Usage / 用法

Single file, zero dependencies, Python 3.8+.

```bash
python env_file_linter.py .env
python env_file_linter.py --json .env              # machine-readable output
python env_file_linter.py --strict .env            # warnings also fail
python env_file_linter.py --allow HOME,PATH .env   # vars defined outside the file
```

Exit code: `0` clean, `1` errors found (or warnings under `--strict`).

## Example / 示例

```
$ python env_file_linter.py examples/bad/.env
warning [W009] examples/bad/.env:line 2: value of 'API_KEY' looks like a real OpenAI-style API key; do not commit this file
error [E002] examples/bad/.env:line 3: duplicate key 'API_KEY' (first defined on line 2); later value wins silently
error [E003] examples/bad/.env:line 9: unclosed " quote in value of 'UNCLOSED'
warning [W005] examples/bad/.env:line 11: 'REF' references ${MISSING_VAR}, which is not defined in this file
4 error(s), 7 warning(s)
```

## Why this exists

`.env` files have no schema and no compiler. A duplicated key means the
second value wins with no warning. An unquoted `hello world` becomes just
`hello`. A `${DB_HOST}` that was never defined becomes an empty string —
and the app connects to the wrong host, or to localhost, and nobody knows
why. This linter catches those before the file reaches production — and it
runs in CI too (`--json` + `--strict`).

## Tests / 测试

```bash
python env_file_linter.py examples/good/.env   # exit 0
python env_file_linter.py examples/bad/.env    # exit 1, 4 errors + 7 warnings
```

## License

MIT
