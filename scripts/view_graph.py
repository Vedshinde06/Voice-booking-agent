#!/usr/bin/env python
"""View the LangGraph workflow diagram."""
import webbrowser
import tempfile
import os

# Read the Mermaid diagram
with open("docs/booking_agent_graph.mmd", "r") as f:
    mermaid_code = f.read()

# Create an HTML file with Mermaid.js
html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <title>Booking Agent Graph</title>
    <script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; background: #fafafa; }}
        .container {{ max-width: 1200px; margin: 0 auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
        h1 {{ color: #1a1a2e; text-align: center; }}
        .mermaid {{ text-align: center; }}
        .legend {{ margin-top: 20px; padding: 15px; background: #f5f5f5; border-radius: 5px; }}
        .legend-item {{ display: inline-block; margin: 5px 15px; font-size: 14px; }}
        .color-box {{ display: inline-block; width: 20px; height: 20px; margin-right: 8px; vertical-align: middle; border-radius: 3px; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Booking Agent - LangGraph Workflow</h1>
        <div class="mermaid">
{mermaid_code}
        </div>
        <div class="legend">
            <strong>Legend:</strong>
            <span class="legend-item"><span class="color-box" style="background:#e8f5e9;border:2px solid #2e7d32"></span>Start/End</span>
            <span class="legend-item"><span class="color-box" style="background:#e3f2fd;border:2px solid #1565c0"></span>Process Nodes</span>
            <span class="legend-item"><span class="color-box" style="background:#fff3e0;border:2px solid #ef6c00"></span>Decisions</span>
            <span class="legend-item"><span class="color-box" style="background:#fce4ec;border:2px solid #c2185b"></span>Terminal States</span>
        </div>
        <p style="text-align:center; color:#666; margin-top:20px;">
            Generated from LangGraph StateGraph with dynamic routing via Command(goto=...)
        </p>
    </div>
    <script>
        mermaid.initialize({{ startOnLoad: true, theme: 'default', flowchart: {{ curve: 'linear' }} }});
    </script>
</body>
</html>
"""

# Write HTML file
with open("docs/booking_agent_graph.html", "w") as f:
    f.write(html_content)

print("Generated docs/booking_agent_graph.html")
print("Opening in browser...")

# Open in browser
webbrowser.open(f"file://{os.path.abspath('docs/booking_agent_graph.html')}")