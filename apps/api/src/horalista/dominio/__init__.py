"""Domain layer: business rules for the agenda. Knows nothing about HTTP or AI.

Every caller (agent tools, MCP server, admin panel) goes through these functions, so a rule
written here is enforced everywhere.
"""
