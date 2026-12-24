return {
  {
    "folke/snacks.nvim",
    opts = {
      bigfile = {
        enabled = true,
        size = 1024 * 1024, -- 1MB (tighter than default 1.5MB)
        line_length = 1000,
      },
      scroll = { enabled = false },
      styles = {
        terminal = {
          height = 0.2,
          wo = {
            winbar = "",
          },
        },
      },
    },
  },
}
