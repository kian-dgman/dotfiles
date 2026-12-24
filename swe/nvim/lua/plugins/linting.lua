return {
  {
    "mfussenegger/nvim-lint",
    opts = {
      -- Run external linters (e.g., golangci-lint) on save instead of every InsertLeave
      events = { "BufWritePost" },
    },
  },
}
