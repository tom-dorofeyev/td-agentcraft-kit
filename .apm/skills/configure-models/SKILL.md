---
name: configure-models
description: Configure the models for installed Agentcraft agents. Use only when the user explicitly invokes configure-models.
disable-model-invocation: true
---

# Configure models

Run this skill only after the user explicitly invokes `configure-models`. If it was loaded implicitly, stop before taking any action.

1. With APM installation complete, work from the consuming project's root. Resolve the script path relative to this installed skill.
2. Run the following command in a terminal where the user can answer prompts. It requires Bash and Python 3.11 or later.

   ```sh
   bash "<absolute-skill-directory>/scripts/configure-models.sh"
   ```

3. Let the user select the harness or SDK, installation scope, and models. Enter keeps an agent's current model setting. The script previews the paths and selections before writing.

Use the runtime and credentials on the machine where the user runs their harness. If your shell cannot pass through terminal input or cannot access that signed-in runtime, give the user the resolved command to run on their machine. If automatic discovery is unavailable, help them use the selected harness's model picker and copy exact IDs into the script. The Copilot CLI lookup uses the Node.js Copilot SDK if it is installed in the consuming project. The IDE uses its own picker.

The script edits deployed kit agents for the selected target and scope. Verify the result in a fresh harness session. APM can replace deployed files on reinstall or update.
