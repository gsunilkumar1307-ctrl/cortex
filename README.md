# Cortex — Autonomous Agentic AI Desktop Operator

### Your Personal AI. Your Desktop. Your Control.

Cortex is a personal autonomous agentic AI desktop operator designed to make everyday computer interactions more intelligent, natural, and efficient. It allows users to communicate through natural language using text or voice, understand their requests, plan tasks, and interact with applications on their desktop.

Unlike traditional voice assistants that mainly respond to questions or perform predefined commands, Cortex is designed to go beyond conversation. It aims to understand user intent, break complex requests into actionable steps, interact with the computer, and verify task execution while keeping the user in control of important decisions.

Built for macOS, Cortex combines agentic reasoning, computer-use automation, application interaction, memory, and human approval mechanisms into a unified desktop assistant.

---

## 🚀 Vision

The vision behind Cortex is to create an AI assistant that can work with the user, understand their workflow, and operate their computer through natural interaction.

Whether the user wants to search for information, interact with websites, manage emails, communicate through messaging applications, or perform desktop tasks, Cortex is designed to act as an intelligent operator rather than just a chatbot.

**The goal is simple: let users describe what they want to accomplish, while Cortex handles the steps required to accomplish it—with appropriate supervision and control.**

---

## ✨ Core Features

### 🧠 Agentic Intelligence
- Understands natural-language instructions and user intent.
- Uses agentic reasoning and task planning to break requests into actionable steps.
- Supports multi-step task execution and workflow orchestration.
- Uses LangGraph for agent workflow coordination.
- Integrates with Qwen through Ollama for local model execution.

### 🖥️ Computer-Use Automation (CUA)
- Designed around a Computer-Use Agent (CUA) as the primary computer interaction and execution layer.
- Uses visual observation and computer interaction to work with the desktop.
- Supports mouse and keyboard-based interaction with applications.
- Intended to support browser automation and native macOS application workflows.
- Enables Cortex to interact with applications through their visible interfaces rather than relying exclusively on application-specific APIs.

### 🌐 Browser Interaction
- Interacts with websites through computer-use automation.
- Supports navigation, searching, information extraction, and multi-step browser workflows.
- Aims to verify actions and recover from common interaction failures.
- Keeps the browser interaction process under the control of Cortex's agent and safety mechanisms.

### 📧 Email and Communication
- Designed to support natural-language email workflows through Apple Mail.
- Supports recipient resolution, email composition, and conversational editing.
- WhatsApp interaction is part of the planned desktop communication workflow.
- Requires explicit user approval before sending consequential communications.
- Separates message preparation from final execution.

### 🎙️ Voice and Text Interaction
- Supports natural-language interaction through text and optional voice.
- Designed to provide a consistent context across text and voice interactions.
- Allows users to interact with Cortex conversationally.
- Provides a text-based interaction path when voice is unavailable.

### 🧩 Memory and Persistence
- Uses local persistence for maintaining task and application state.
- Supports storing relevant information to help maintain continuity across workflows.
- Uses SQLite for durable local task data.
- Designed with privacy and controlled data handling in mind.

### 🔐 Human-in-the-Loop Safety
- Keeps users in control of sensitive and consequential actions.
- Requires explicit approval before sending emails or messages.
- Separates planning, preparation, approval, and execution.
- Supports execution verification and audit-oriented task tracking.
- Avoids treating an attempted action as successful without verification.

### 🔌 Supporting Tool Integrations
- Supports modular integrations through the Model Context Protocol (MCP).
- MCP is used as a supporting integration layer for compatible tools and services.
- Computer-use automation remains the intended primary layer for browser and native desktop interaction.
- Additional integrations can extend Cortex's capabilities without making MCP the main computer-control engine.

---

## 🏗️ System Architecture

Cortex is organized around an agentic architecture in which reasoning, computer interaction, and safety are handled by distinct cooperating components.

```mermaid
flowchart TD
    A["User"] --> B["Cortex Desktop Interface"]
    B --> C["Voice and Text Interaction"]
    C --> D["Agent Intelligence Layer"]
    D --> E["Qwen / Ollama"]
    D --> F["LangGraph Orchestration"]
    D --> G["Planning and Memory"]
    D --> H["CUA Driver"]
    H --> I["Browser and Websites"]
    H --> J["Native macOS Applications"]
    J --> K["Apple Mail"]
    J --> L["WhatsApp"]
    D --> M["Supporting MCP Integrations"]
    D --> N["Safety and Approval Layer"]
    N --> O["Execution Verification and Audit"]
    O --> P["Task Results to User"]
```

### Architecture Components

| Component | Responsibility |
|---|---|
| Desktop Interface | Provides the user-facing interaction environment. |
| Voice and Text Layer | Receives and processes user instructions. |
| Agent Intelligence | Understands requests and coordinates task execution. |
| Qwen / Ollama | Provides the configured language-model capabilities. |
| LangGraph | Coordinates agent workflows and execution steps. |
| CUA Driver | Primary computer interaction layer for browser and desktop operations. |
| MCP Integrations | Provides supporting access to compatible tools and services. |
| Safety and Approval | Controls sensitive actions and user authorization. |
| Persistence and Audit | Maintains task state and execution records. |

---

## 🛠️ Technology Stack

| Area | Technologies |
|---|---|
| Desktop Application | Electron, React |
| Frontend Development | JavaScript, CSS, Vite |
| Backend | Python |
| Agent Orchestration | LangGraph |
| Language Model Runtime | Ollama |
| Language Model | Qwen |
| Computer Interaction | Computer-Use Agent (CUA) |
| Tool Integration | Model Context Protocol (MCP) |
| Local Database | SQLite |
| Voice Interaction | Speech processing and voice integration components |
| Version Control | Git, GitHub |

*The technology list describes the project's architecture and intended integration areas; individual capabilities may have different implementation and validation statuses.*

---

## 📂 Project Structure

```text
Cortex/
│
├── apps/
│   └── desktop/
│       ├── electron/
│       └── src/
│
├── backend/
│   ├── agent/
│   ├── api/
│   ├── capabilities/
│   ├── core/
│   ├── integrations/
│   ├── mcp/
│   ├── persistence/
│   ├── tools/
│   └── voice/
│
├── config/
├── docs/
├── scripts/
├── tests/
│
├── package.json
├── README.md
└── .gitignore
```

---

## ⚙️ Getting Started

### Prerequisites

- macOS
- Node.js and npm
- Python
- Ollama
- A compatible Qwen model
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/gsunilkumar1307-ctrl/cortex.git
cd cortex
```

### 2. Install Dependencies

```bash
npm run setup
```

### 3. Configure the Environment

Create your local environment file using the provided example:

```bash
cp .env.example .env
```

Configure the required model and application settings according to the project's environment configuration.

### 4. Start Cortex

```bash
npm start
```

*Refer to the repository's scripts and configuration files for the exact setup requirements of your current version.*

---

## 🔒 Privacy and Security

Cortex is designed with user control and responsible computer automation in mind.

- Local persistence for task-related data.
- Controlled access to desktop resources.
- Human approval for sensitive actions.
- No automatic sending of emails or messages without explicit approval.
- Execution verification to distinguish successful actions from failures.
- Configurable model and integration settings.

---

## 🧪 Testing and Validation

Cortex includes a test suite for evaluating agent workflows, application integrations, task execution, and safety mechanisms.

Run the available project checks using the repository's configured scripts:

```bash
npm test
npm run verify
npm run build
```

Actual test results and feature acceptance should be checked against the current repository version.

---

## 🎯 Future Scope

The project can be extended with capabilities such as:

- More reliable autonomous desktop operation.
- Expanded CUA-driven application support.
- Improved multi-step planning and recovery.
- Better long-term contextual memory.
- More advanced voice interaction.
- Additional application and service integrations.
- Improved workflow verification and execution monitoring.

---

## 👨‍💻 Developer

**G Sunil Kumar**

GitHub: [@gsunilkumar1307-ctrl](https://github.com/gsunilkumar1307-ctrl)

Project: [Cortex — Autonomous Agentic AI Desktop Operator](https://github.com/gsunilkumar1307-ctrl/cortex)

---

<p align="center">
  <strong>Cortex — Your Personal AI. Your Desktop. Your Control.</strong>
</p>
