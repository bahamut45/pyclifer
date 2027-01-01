# Configuration Management

pyclifer provides powerful configuration management through the `CustomConfigOption` class, which extends
click-extra's configuration support with multi-location search and Linux system conventions.

## Overview

The configuration system supports:

- **Multiple file formats**: TOML, YAML, JSON, JSONC
- **Multiple search locations**: System-wide and user-specific directories
- **Environment variable integration**: Automatic mapping with configurable prefixes
- **Glob pattern support**: Wildcard matching for configuration files
- **Cross-platform compatibility**: Linux-specific features with fallbacks

## CustomConfigOption Features

### 1. Multi-location Support

The configuration system searches for files in multiple locations automatically:

- **System-wide configuration** (Linux only): `/etc/<cli_name>/`
- **User-specific configuration**: `~/.config/<cli_name>/` (or platform equivalent)
- **Explicitly provided paths**: Via `--config` option

### 2. Linux System Integration

On Linux, pyclifer follows standard conventions by looking for system-wide configuration in `/etc/<cli_name>/`.
This allows system administrators to set default configurations for all users.

### 3. Multiple Format Support

Configuration files can be written in:

- **TOML** (recommended): `config.toml`
- **YAML**: `config.yaml` or `config.yml`
- **JSON**: `config.json`
- **JSONC**: `config.jsonc`, JSON with comments and trailing commas

### 4. Glob Pattern Support

Use wildcard patterns to specify configuration files:

```bash
myapp --config "/etc/myapp/*.toml"
myapp --config "~/.config/myapp/dev-*.yaml"
```

Give `--config` a file or a pattern, not a directory: whether a directory is accepted depends on
the installed click-extra version. When a pattern matches several files, only one is applied, the
first in alphabetical order. pyclifer does not change that choice, which is click-extra's.

Paths joined with `|` are one search, not a priority list. With full paths, the file applied may not
be the first one written, so give a single file when it matters which one is applied.

## Configuration Search Order

Without `--config`, pyclifer reads every file it finds and merges them. From the lowest to the
highest priority:

1. **System-wide** (Linux only): `/etc/<cli_name>/*.{toml,yaml,yml,json,jsonc,ini,xml,plist,sqlite,sqlite3,conf}`
2. **User-specific**: `~/.config/<cli_name>/*.{toml,yaml,yml,json,jsonc,ini,xml,plist,sqlite,sqlite3,conf}`

Files found later override values from earlier files, so users can override system defaults.
Within one directory, files are read in alphabetical order, so `production.toml` overrides
`base.toml`.

The merge is deep: tables (including the section of a sub-command) are merged key by key, and
lists are concatenated. A key defined only in the system file is kept when the user file does not
define it.

```toml
# /etc/myapp/config.toml
[myapp.connect]
timeout = 60
database-url = "postgres://prod-server/myapp"

# ~/.config/myapp/config.toml
[myapp.connect]
timeout = 10
```

`myapp connect` then runs with `timeout = 10` (user) and the system `database-url`.

An explicit path passed via `--config` replaces this automatic search: only that file is read.

## Environment Variables

All options automatically support environment variables with a configurable prefix.

### Automatic Mapping

For a CLI named "myapp" with prefix "MYAPP":

| CLI Option       | Environment Variable | Example                                               |
|------------------|----------------------|-------------------------------------------------------|
| `--database-url` | `MYAPP_DATABASE_URL` | `export MYAPP_DATABASE_URL="postgres://localhost/db"` |
| `--timeout`      | `MYAPP_TIMEOUT`      | `export MYAPP_TIMEOUT="30"`                           |
| `--config`       | `MYAPP_CONFIG`       | `export MYAPP_CONFIG="/etc/myapp/prod.toml"`          |

### Setting the Environment Variable Prefix

```python
from pyclifer import app_group


@app_group(auto_envvar_prefix="MYAPP")
def cli():
    """My application."""
    pass
```

## Configuration File Structure

Configuration files in click-extra (and pyclifer) automatically derive their structure from your CLI commands and
options. The structure mirrors your command hierarchy — you don't manually create arbitrary sections.

### How It Works

- Everything goes under a top section named after the application
- Options of the main group go directly in that section
- Command-specific options go under the command name
- Sub-commands create nested sections

The name of the top section is the `name` given to `@app_group`, or the name of the decorated function.
The folder searched is named after the command the user types. Give both the same name to avoid
surprises.

### Example CLI Structure

```python
from pyclifer import app_group, command, option
import click


@app_group(name="myapp")
def cli():
    """myapp cli."""
    pass


@cli.command()
@option("--database-url", help="Database URL")
@option("--timeout", type=int, default=30, help="Timeout")
def connect(database_url, timeout):
    """Connect to database."""
    pass


@cli.command()
@option("--output-file", help="Output file path")
@option("--format", type=click.Choice(["json", "yaml"]), help="Output format")
def export(output_file, format):
    """Export data."""
    pass
```

### Corresponding Configuration Files

**config.toml**:

```toml
[myapp.connect]
database-url = "postgres://localhost/myapp"
timeout = 60

[myapp.export]
output-file = "/tmp/export.json"
format = "json"
```

**config.yaml**:

```yaml
myapp:
  connect:
    database-url: "postgres://localhost/myapp"
    timeout: 60
  export:
    output-file: "/tmp/export.json"
    format: "json"
```

**config.json**:

```json
{
  "myapp": {
    "connect": {
      "database-url": "postgres://localhost/myapp",
      "timeout": 60
    },
    "export": {
      "output-file": "/tmp/export.json",
      "format": "json"
    }
  }
}
```

### Key Configuration Rules

1. **The application is the top section**: anything written outside `[myapp]` is ignored
2. **Command names become section names**: `connect` is configured in `[myapp.connect]`
3. **Option names map directly**: `--database-url` is written `database-url` or `database_url`
4. **Nested commands create nested sections**: a sub-group adds one level
5. **Main group options sit in the top section**: `output-format = "json"` under `[myapp]`

### Common Mistakes

❌ **Wrong — arbitrary sections:**

```toml
[database]   # Does not match any command
url = "postgres://localhost/db"
```

✅ **Correct — command-based sections:**

```toml
[myapp.connect]   # Matches the "connect" command
database-url = "postgres://localhost/db"
timeout = 30
```

## Usage Examples

### System Configuration (Linux)

```bash
sudo mkdir -p /etc/myapp
sudo tee /etc/myapp/config.toml << EOF
[myapp.connect]
database-url = "postgres://prod-server/myapp"
timeout = 60
EOF

myapp connect  # picks up system config automatically
```

### User Configuration

```bash
mkdir -p ~/.config/myapp
cat > ~/.config/myapp/config.toml << EOF
[myapp.connect]
database-url = "postgres://localhost/myapp_dev"
timeout = 10
EOF
```

### Override with Environment Variables

```bash
export MYAPP_TIMEOUT="60"
myapp connect  # Uses timeout=60, overriding config file
```

### Explicit Configuration File

```bash
myapp --config /path/to/custom-config.toml connect
```

## Files That Cannot Be Used

A configuration file that cannot be read or parsed stops the command. The message names the file and the cause:

```
Cannot read the configuration file /home/alice/.config/myapp/config.toml: not valid UTF-8.
```

This covers:

- a file that is not UTF-8, for the text formats;
- a file the user has no permission to read;
- a malformed file, which no format matching its name can read, including one whose root is not a
  table: `not a valid TOML configuration`.

An empty file, or one holding comments only, is not an error. A `.conf` file is read as a list of
command line options, which accepts about any text: one written for another program is not reported.

With `--output-format json` or `yaml`, the message is also in the answer on stdout, wherever the
option is written on the command line. `--help` and `--version` keep working, even after a `--config`
naming a file that cannot be used: the problem is then a warning.

The exit code tells a script what to fix. It is also the `error_code` of the structured answer:

| Cause | Exit code |
|-------|-----------|
| not UTF-8, or malformed | `ExitCode.INVALID_INPUT` (5) |
| no permission to read | `ExitCode.PERMISSION_DENIED` (4) |
| any other read error | `ExitCode.ERROR` (1) |

On a bare call (`myapp` alone) the help is printed, then the message, and the exit code is 2 whatever
the cause.

An application may prefer to go on without a file it found on its own:

```python
from pyclifer import app_group


@app_group(config_errors="warn")
def cli():
    """My CLI that skips the configuration files it cannot use."""
    pass
```

| `config_errors` | A file found on its own | A file named with `--config` or its environment variable |
|-----------------|-------------------------|----------------------------------------------------------|
| `"error"`, the default | the command stops | the command stops |
| `"warn"` | a warning on stderr, and the other files are applied | the command stops |

A pattern or a folder given to `--config` asks for the first usable file, whatever `config_errors` says:
a file that cannot be used is left out with a warning, and the next one is applied. The command stops
when none can be used.

The warning is a log record, so `--verbosity ERROR` hides it. Any other value of `config_errors` raises
`ValueError`.

### Nothing to Load from `--config`

A value given to `--config`, or to its environment variable, must lead to a configuration:

| The value leads to | Message | Exit code |
|---|---|---|
| no file, or a URL answering "not found" | `No configuration file found at <value>.` | `ExitCode.NOT_FOUND` (3) |
| only files whose name matches no format | `<file>: no format matches its name.` | `ExitCode.INVALID_INPUT` (5) |
| a file holding comments only | `<file> parses as TOML but holds no configuration.` | `ExitCode.INVALID_INPUT` (5) |
| a URL whose content no format can read | `No configuration can be read from <url>.` | `ExitCode.INVALID_INPUT` (5) |
| a URL that cannot be reached | `Cannot read the configuration file <url>: Connection refused.` | `ExitCode.ERROR` (1) |

An empty file, such as `/dev/null`, is accepted: the application runs on its defaults.

### Wrong Shape

A file can be valid and still not fit the application. These shapes are checked, in the section of the
application, with keys written as tables or with dots (`"show.tag"`):

| The key names | It must hold | Message |
|---|---|---|
| the application, a group or a command | a table | `expects a table` |
| an option with `multiple=True` | a list | `expects a list` |
| an option with `nargs=2` | a list of 2 values, or a text that click splits into 2, such as `"a b"` | `expects a list of 2 values` |
| an option with both | a list of lists of 2 values | `expects a list of lists of 2 values` |

```
Cannot read the configuration file /home/alice/.config/myapp/config.toml: myapp.deploy.tag expects a list.
```

The exit code is `ExitCode.INVALID_INPUT` (5). `config_strict` says which commands are concerned:

```python
from pyclifer import app_group


@app_group(config_strict=True)
def cli():
    """My CLI that refuses a file with anything misshapen."""
    pass
```

With `tag = "solo"` in the section of `deploy`:

| | `config_strict=False`, the default | `config_strict=True` |
|---|---|---|
| `config_errors="error"` | `deploy` stops, the other commands run | every command stops |
| `config_errors="warn"` | `deploy` warns and runs without this value | the whole file is left out, with a warning |

By default the error appears only when the value is needed: not for another command, not for `--help`,
and not when the option is given on the command line or by its environment variable.

An empty section holds no setting and is ignored. Keys the application does not know are not checked:
`config_strict` is not the option of the same name that `click_extra` commands take.

### Hidden Files

A file whose name starts with a dot, such as `.local.toml`, is never read: none of the file patterns
match it. pyclifer reports no error about it, even when it is unreadable, like the `._config.toml` that
macOS leaves beside a copied file. `--verbosity DEBUG` logs each file ignored this way. Naming a hidden
file with `--config` is refused, as no format matches its name, unless the application declares
`file_format_patterns` that match it.

### Ignored Without a Message

These change nothing and are not reported:

- a file found in a configuration folder whose extension is not in the
  [search patterns](#configuration-search-order);
- an empty file, or one holding comments only;
- a section or a key written outside the section of the application;
- a key or a section the application does not know, such as a misspelled option;
- an empty section.

When a setting has no effect, check these first.

## Configuration in Code

### Automatic Configuration Option

`@app_group` adds the configuration option automatically:

```python
from pyclifer import app_group


@app_group(add_config_option=True)  # default
def cli():
    """My CLI with automatic config option."""
    pass
```

### Disabling Automatic Configuration

```python
from pyclifer import app_group


@app_group(add_config_option=False)
def cli():
    """My CLI without config option."""
    pass
```

### Custom Configuration Option

```python
import click_extra
from pyclifer import app_group, CustomConfigOption


@click_extra.option(
    "--config", "-C",
    cls=CustomConfigOption,
    help="Custom configuration file location",
    config_errors="warn",  # optional, "error" by default
    config_strict=True,  # optional, False by default
)
@app_group(add_config_option=False)
def cli():
    """My CLI with a custom config option."""
    pass
```

## Troubleshooting

### Configuration Not Found

1. Check file permissions (readable by the user)
2. Verify file format syntax (use a validator for TOML/YAML/JSON)
3. Check search paths with debug output: `myapp -v DEBUG command` logs every location searched
   (with `--help` alone, those lines do not appear)
4. Verify environment variable names match the expected pattern

### Multiple Configuration Files

Files are merged in order — later files override earlier ones:

```
/etc/myapp/base.toml
/etc/myapp/production.toml
~/.config/myapp/personal.toml
```

### Environment Variable Conflicts

Environment variables take precedence over configuration files:

```bash
# Config file has timeout = 30, but:
export MYAPP_TIMEOUT="60"
myapp connect  # Uses timeout=60
```

## See Also

- [Getting Started](getting-started.md)
- [Examples](examples.md)

## click-extra 9 and 10

Python 3.10 stays on click-extra 9.5.1. On Python 3.11 and later, a fresh install gets
click-extra 10. The differences measured between the two:

| Case | click-extra 9 | click-extra 10 |
|------|---------------|----------------|
| XML file with a single element for a `multiple` option | `Value must be an iterable.` | a list of one value |
| list written in an INI file | `Value must be an iterable.` | read as a list |
| `--config` given a directory that holds configuration files | refused | the first file is applied |
| command name colour in plain help | bright white | terminal default |
| `{env_info}` in a `version_option` message | prints a dictionary | `AttributeError` |

Write configuration files in TOML, encoded in UTF-8, to get the same values on both.

An application that uses `click_extra` directly should read its changelog. To stay on click-extra 9
on Python 3.11 and later, add `click-extra<10` to the dependencies of your application.
