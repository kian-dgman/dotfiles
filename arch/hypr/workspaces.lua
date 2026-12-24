-- Predefined persistent workspaces (1-3)
for i = 1, 3 do
	hl.workspace_rule({
		workspace = tostring(i),
		persistent = true,
	})
end
