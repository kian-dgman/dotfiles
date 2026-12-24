-- Keymaps are automatically loaded on the VeryLazy event
-- Default keymaps that are always set: https://github.com/LazyVim/LazyVim/blob/main/lua/lazyvim/config/keymaps.lua
-- Add any additional keymaps here

vim.keymap.set("v", "<leader>as", function()
  -- 1. Save the current content of register 'v' so we don't clobber your clipboard
  local saved_reg = vim.fn.getreg("v")

  -- 2. Yank the visual selection into register 'v'
  vim.cmd('noau normal! "vy')
  local text = vim.fn.getreg("v")

  -- 3. Restore the original content of register 'v'
  vim.fn.setreg("v", saved_reg)

  -- 4. Get the relative file path for context
  local file_path = vim.fn.expand("%:.")

  -- 5. Format the prompt payload
  local payload = string.format("Context from `%s`:\n```\n%s\n```\n", file_path, text)

  -- 6. Write to a temp file and send to Tmux's last active pane
  local tmpfile = vim.fn.tempname()
  local f = io.open(tmpfile, "w")
  if not f then
    vim.notify("Error: Could not create temp file for Tmux transfer.", vim.log.levels.ERROR)
    return
  end
  f:write(payload)
  f:close()

  vim.fn.system({ "tmux", "load-buffer", tmpfile })
  os.remove(tmpfile)
  if vim.v.shell_error ~= 0 then
    vim.notify("Tmux load-buffer failed.", vim.log.levels.ERROR)
    return
  end

  vim.fn.system({ "tmux", "paste-buffer", "-p", "-t", "{last}" })
  if vim.v.shell_error ~= 0 then
    vim.notify("Tmux paste-buffer failed.", vim.log.levels.ERROR)
    return
  end

  vim.notify("Sent to Gemini!")
end, { desc = "Send selection to Gemini CLI in last Tmux pane" })
