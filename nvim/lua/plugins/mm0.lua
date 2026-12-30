-- return { "digama0/mm0", rtp = "vim" }
---@type LazySpec
return {
  {
    "digama0/mm0",
    dir = vim.fn.expand "~/projects/mm0/vim",
    lazy = false,
  },
  {
    "AstroNvim/astrolsp",
    ---@type AstroLSPOpts
    opts = {
      servers = {
        "mm0_ls",
      },
      config = {
        mm0_ls = {
          -- cmd = { "/home/srghma/mm0-debug.sh" },
          -- cmd = { "mm0-rs", "server", "-d" },
          cmd = { "mm0-rs", "server" },
          filetypes = { "metamath-zero" },
          root_markers = { ".git" },
          -- Send an empty object {} so the server doesn't panic on 'null'
          init_options = vim.empty_dict(),
        },
      },
    },
  },
}
