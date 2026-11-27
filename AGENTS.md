# OPTICO project instructions

- Use Django REST Framework, PostgreSQL, JWT, and React with Vite.
- Use docs/MVP-v4.md as the requirements reference.
- Inspect existing files and migrations before making changes.
- Enforce branch access on the backend using the authenticated user's assignment.
- Use synthetic data for local development and tests.
- Implement the requested milestone, run relevant tests, and fix failures.
- Report which commands ran, which tests passed, and any remaining blockers.
- Ask before deleting existing data, changing production settings, or pushing to Git.
- Before implementing any feature that creates or changes a UI, use Figma MCP to inspect the relevant frame and record its page, frame, and node ID. If the reference is unavailable or ambiguous, stop before UI edits and report it. Reuse the existing project link (https://www.figma.com/design/lYFUX6Rco0TcGCEnAPQlAd/Untitled?node-id=0-1) unless a different link is provided.
- For Stitch-based UI work, use the approved Stitch HTML/CSS as the styling source and its screenshot for visual verification, unless a different reference is explicitly approved. Preserve the original CSS, utility classes, and design tokens where possible; translate exact values into scoped React CSS when a class is unavailable and report the mapping. If an approved export or its styling cannot be read, stop UI edits for that screen and report the missing export.