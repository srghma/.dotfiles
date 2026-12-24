def jqfmt [file: path] {
    let tmp = (mktemp -t)
    try {
        jq . $file | save -f $tmp
        mv -f $tmp $file
    } catch {|err|
        rm -f $tmp
        error make { msg: $"Failed to format ($file): ($err.msg)" }
    }
}
