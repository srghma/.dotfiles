def read-if-exists [p: path] {
  if ($p | path exists) {
    open --raw $p
  } else {
    $"missing: ($p)"
  }
}
