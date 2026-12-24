$env.EDITOR = "nvim"
$env.VISUAL = "nvim"

$env.PROMPT_INDICATOR = ""
$env.PROMPT_INDICATOR_VI_INSERT = ""
$env.PROMPT_INDICATOR_VI_NORMAL = ""
$env.PROMPT_MULTILINE_INDICATOR = "::: "

$env.NIXPKGS_ALLOW_UNFREE = 1

if ($env.USER? == "srghma") {
  load-env (open ~/.dotfiles/secrets/aristotle-lean-key.env)
  load-env (open ~/.dotfiles/secrets/groq-key.env)
  load-env (open ~/.dotfiles/secrets/hugging-face-faster-downloads.env)
}

use std/util "path add"
path add ($nu.home-dir | path join ".dotfiles" "bin")
path add ($nu.home-dir | path join ".local" "bin") # for uv (e.g. mistral)
path add ($nu.home-dir | path join ".bun" "bin")
path add ($nu.home-dir | path join ".npm-global" "bin")

$env.PYTHONPATH = (
  ($env.PYTHONPATH? | default "" | split row (char esep) | where { |p| $p != "" })
  | prepend ($nu.home-dir | path join ".dotfiles" "python")
  | uniq
  | str join (char esep)
)

$env.ENV_CONVERSIONS = {
  NIX_PATH: {
    from_string: { |s| $s | split row ":" }
    to_string: { |v| $v | str join ":" }
  }
  NIX_LD_LIBRARY_PATH: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  INFOPATH: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  XDG_CONFIG_DIRS: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  XDG_DATA_DIRS: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  GIO_EXTRA_MODULES: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  QML2_IMPORT_PATH: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
  QT_PLUGIN_PATH: {
    from_string: { |s| $s | split row (char esep) }
    to_string: { |v| $v | str join (char esep) }
  }
}
