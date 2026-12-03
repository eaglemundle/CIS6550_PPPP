
# Local AI Privacy Protector

**A Local-First AI Prompt Privacy Protection System Using Chrome Extensions and On-Device LLMs.**    

**Category of Topic :** Data Mining and Artificial Intelligence Approaches.   

**Authors :** Myunghee Jung, Jingke Liang.  


## Description

Local AI Privacy Protector is a privacy-focused Chrome extension designed to detect and protect sensitive information in AI prompts before processing.

The system uses Personally Identifiable Information (PII) detection and automated prompt masking to identify sensitive data, such as names, email addresses, and phone numbers. It replaces detected information with placeholders and processes the sanitized prompts using a locally hosted Large Language Model (LLM) through Ollama.

By keeping prompt processing and AI inference on the user's device, the project aims to reduce sensitive data exposure to external AI services and improve user control over personal information.

## Project Timeline

| Phase | Activities |Timeline
|---|---|---|
| Design | Privacy assessment and system architecture | Oct 20 ~ Nov 6 |
| Development | Chrome extension, PII detection, and Ollama integration | Nov 7 ~ Nov 20 |
| Testing | Detection accuracy and network verification | Nov 20 ~ Nov 28 |
| Evaluation | Performance, response quality, and usability | Nov 29 ~ Dec 4 |
| Finalization | DOCUMENTATION (50% of total grade) - methodology, implemetation details, evaluation metrics, limitations, DISCISSIONS, and future steps | Dec 5 ~ Dec 10|

## Key Features

- **PII Detection:** Identify sensitive information using regular expressions and/or Microsoft Presidio.
- **Automatic Prompt Masking:** Replace detected sensitive information with unique placeholders.
- **User Privacy Controls:** Allow users to review and manage detected information.
- **Local AI Processing:** Generate responses using locally hosted LLMs through Ollama.
- **Response Restoration:** Restore original information in AI-generated responses when appropriate.
- **Privacy Protection:** Minimize external data transmission through local-first processing.

## Technology Stack

| Component | Technology |
|---|---|
| Browser Extension | Chrome Extension Manifest V3 |
| Frontend | HTML, CSS, JavaScript |
| Backend | Python, FastAPI |
| PII Detection | Regex, Microsoft Presidio |
| AI Runtime | Ollama |
| Local LLM | llama3.2:3b, mistral:latest, qwen2.5:latest |
| Testing | Python, Chrome DevTools, Wireshark |
| Version Control | Git, GitHub |

## Prototype
#### 0. Figma Design
[Figma Design for the AI Privacy Protector](https://www.figma.com/design/IoPRu6UPcd6Gacm39JSmd9/Privacy-Detection-AI-Prompt-Design?node-id=0-1&t=W4Tleu4gIWieAlYm-1)

#### 1. Main Interface
![Local AI Privacy Protector Demo](assets/demo_ui.png)

#### 2. Live Privacy Detection & Masking
![Live Detection Demo](assets/demo_action1.png)

#### 3. Redacted Output / Settings
![Redacted Output Demo](assets/demo_action2.png)

## System Architecture

```mermaid
flowchart TB
    classDef client fill:#e8f1fa,stroke:#2b6cb0,stroke-width:2px,color:#1a202c
    classDef backend fill:#ebf8ff,stroke:#3182ce,stroke-width:2px,color:#1a202c
    classDef llm fill:#e6fffa,stroke:#2c7a7b,stroke-width:2px,color:#1a202c
    classDef eval fill:#edf2f7,stroke:#4a5568,stroke-width:2px,color:#1a202c
    classDef storage fill:#f7fafc,stroke:#718096,stroke-width:1.5px,stroke-dasharray: 4 4,color:#1a202c

    subgraph Runtime["Runtime Privacy Guard Pipeline (127.0.0.1 Localhost - Zero External Leakage)"]
        direction LR
        subgraph Ext["Chrome Extension (Manifest V3)"]
            UI["Content Script & Popup UI<br/>• Dismiss Button (×)<br/>• Entity Review & Model Select"]:::client
            Storage["Chrome Local Storage<br/>Ephemeral Placeholder Mappings<br/>(<ID> ↔ Original PII)"]:::storage
            UI <-->|"Store / Lookup"| Storage
        end

        subgraph API["FastAPI Backend (:8000)"]
            Orch["API Orchestrator<br/>Request Routing & Session Context"]:::backend
            Presidio["Presidio NER + Custom Canadian Regex<br/>Canadian SIN, Postal Codes, PHI, Secrets<br/>Avg Masking Latency: ~8.30 ms"]:::backend
            Orch <-->|"2. Detect & Mask"| Presidio
        end

        subgraph Ollama["Ollama Local Runtime (:11434)"]
            Engine["Local Inference Engine<br/>Llama 3.2 | Qwen 2.5 | Mistral<br/>100% Offline Inference"]:::llm
        end

        UI -->|"1. Raw User Prompt"| Orch
        Orch -->|"3. Masked Prompt<br/>(<CA_SIN_1>, <PERSON_1>)"| Engine
        Engine -->|"4. Masked Output"| Orch
        Orch -->|"5. Rehydrated Response<br/>(Original PII Restored)"| UI
    end

    subgraph Offline["Offline Benchmark & Validation Pipeline (Backend Evaluation)"]
        direction LR
        Gen["Synthetic Dataset Generator<br/>generate_3000_edge_heavy.py<br/>3,000 Prompts / 4,750 Entities (Seed 42)<br/>40% Baseline + 60% Edge Cases"]:::eval
        Runner["Evaluation Runner<br/>evaluate.py & benchmark_models.py<br/>Accuracy, Latency & Model Comparison"]:::eval
        Metrics["Empirical Metrics & Audit<br/>• Detection: 8.30 ms | 74.34% Recall | 67.26% F1<br/>• LLM Integrity: Leak & Restoration Rates<br/>• Network Isolation: DevTools 127.0.0.1 Audit"]:::eval
        Gen -->|"Runs 3,000-Prompt Suite"| Runner
        Runner -->|"Aggregates Results"| Metrics
    end

    Runner -.->|"Test Batch (/api/mask, /api/chat)"| Orch
```

All prompt processing and AI inference are intended to remain on the local machine without requiring external AI APIs.

## Project Structure
```text
CIS6550_PPPP/
├── extension-FE/                   # Chrome Extension (Manifest V3 Frontend)
│   ├── manifest.json               # Extension permissions & popup configuration
│   ├── popup.html                  # Popup UI layout with top-level model selector
│   ├── popup.css                   # Readable dark-mode styling (760px width)
│   └── popup.js                    # FastAPI integration & auto-regeneration logic
│
├── backend/                        # Local-First FastAPI & Presidio Inference Server
│   ├── main.py                     # API endpoints (/api/mask, /api/chat, /api/restore)
│   ├── pii_config.py               # Custom regex rules, medical deny-lists, & allow-lists
│   ├── models.json                 # Externalized Ollama model configuration
│   ├── benchmark_models.py         # Multi-model latency & token integrity benchmark
│   ├── benchmark_model_3000.py     # Large-scale (3,000-case) model benchmark runner
│   ├── evaluate.py                 # PII detection precision/recall evaluation
│   ├── generate_3000_edge_heavy.py # Synthetic edge-heavy PII dataset generator
│   └── requirements.txt            # Python dependencies
│
├── data/                           # Evaluation & Benchmark Datasets
│   ├── benchmark_3000_edge_heavy.json # 3,000 edge-heavy synthetic PII test cases
│   └── test_cases.json             # Standard PII validation test cases
│
├── start.bat                       # One-click Windows launcher
├── start.sh                        # One-click macOS/Linux launcher
├── README.md                       # Setup instructions, architecture overview, & Ollama guide
└── .gitignore                      # Git ignore rules (.venv, __pycache__, _local/)
```

## Installation and Setup

### Prerequisites
- **Python 3.10+** (Tested on Python 3.13 and Python 3.14)
- **Ollama**: Download and install from [https://ollama.com](https://ollama.com)
- **Google Chrome**

---

### Option A: Quick Start (Recommended)
We provide automated scripts that set up the virtual environment, install dependencies (including `en_core_web_sm`), pull the default local model (`llama3.2:3b`), and launch the FastAPI server.

1. **Clone the GitHub Repository**
   ```bash
   git clone https://github.com/eaglemundle/CIS6550_PPPP.git
   ```

2. **Start the Local Backend**
   * **Windows**: Double-click `start.bat` (or run `start.bat` in your terminal).
   * **macOS / Linux**:
     ```bash
     chmod +x start.sh
     ./start.sh
     ```
   *(Keep the terminal window open while using the extension.)*

---

### Option B: Manual Setup
If you prefer to set up and run the backend manually:

1. **Set Up the Python Environment**
   ```bash
   python -m venv .venv
   ```
   * **Windows**: `.venv\Scripts\activate`
   * **macOS / Linux**: `source .venv/bin/activate`

2. **Install Dependencies & spaCy Model**
   ```bash
   pip install -r backend/requirements.txt
   python -m spacy download en_core_web_sm
   ```

3. **Pull the Default Local Model via Ollama**
   Ensure the Ollama service is running, then pull the default model:
   ```bash
   ollama pull llama3.2:3b
   ```

4. **Start the Local Backend**
   ```bash
   cd backend
   uvicorn main:app --host 127.0.0.1 --port 8000
   ```

---

### Load the Chrome Extension
1. Open Google Chrome and navigate to `chrome://extensions`.
2. Enable **Developer mode** (toggle in the top-right corner).
3. Click **Load unpacked** and select the **`extension-FE/`** directory.
4. Open the extension from your Chrome toolbar and start testing.

| Step 1 | → | Step 2 | → | Step 3 | → | Step 4 |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| [![Image 1](./assets/Chrome-extension01.png)](./assets/Chrome-extension01.png) | → | [![Image 2](./assets/chrome-extension02.png)](./assets/chrome-extension02.png) | → | [![Image 3](./assets/Chrome-extension03.png)](./assets/Chrome-extension03.png) | → | [![Image 4](./assets/Chrome-extension04.png)](./assets/Chrome-extension04.png) |

---

### Running Benchmarks (Optional)
The extension runs out of the box with `llama3.2:3b`. If you wish to reproduce our model benchmarks (`benchmark_models.py`, `beackmark_model_3000.py`, `evaluate.py`), please pull the additional models configured in `backend/models.json` via Ollama first:

```bash
ollama pull qwen2.5:latest
ollama pull mistral:latest
```

Then activate your virtual environment and run the benchmark scripts from the `backend/` directory:
```bash
cd backend
python benchmark_models.py
```


### Load the Chrome Extension
1. Open Google Chrome and navigate to `chrome://extensions`.
2. Enable **Developer mode** (toggle in the top-right corner).
3. Click **Load unpacked** and select the **`extension-FE/`** directory.
4. Open the extension from your Chrome toolbar and start testing.

---


## Testing and Evaluation

The prototype will be evaluated using synthetic prompts containing different categories of sensitive information.

| Evaluation Area | Measurement |
|---|---|
| PII Detection | Precision, Recall, F1-score |
| Privacy Protection | External network transmission |
| Performance | Processing and inference latency |
| Response Quality | Usefulness of masked-prompt responses |
| Usability | Ease of use and clarity of privacy controls |


## Privacy and Security Considerations

**Note:** Local processing reduces exposure to external services but does not automatically guarantee complete security or legal compliance.
- **Local Processing:** Prompts are sanitized and processed through local FastAPI and Ollama services to minimize external data exposure.  

- **Network Isolation:** Network testing confirmed no observed external PII transmission during evaluation.  

- **Data Protection:** Placeholder mappings and sensitive information are handled locally; however, residual data may remain in browser storage, application logs, memory, or OS swap files.  

- **Access Control:** The backend uses localhost (127.0.0.1) and restricts model selection to approved local models.

- **User Control:** Users can review detected information before processing and control response restoration.

- **Privacy Principles:** The design considers PIPEDA, Privacy by Design, and OPC guidance on meaningful consent and transparency.

## Limitations
- **Detection Accuracy:** The pipeline achieved 74.34% recall and 67.26% F1-score, indicating remaining false positives and missed sensitive information.  

- **Contextual Detection:** Regex and lightweight NER may misclassify technical terms or miss unstructured and uncommon PII.  

- **Model Performance:** Local LLMs have hardware-dependent latency and may inconsistently preserve placeholders.  

- **Endpoint Security:** Sensitive information may remain in memory, browser storage, and operating-system swap files.  

- **Deployment:** Users must install and maintain Python, FastAPI, Ollama, and local model files.  

- **Usability:** Manual privacy reviews and local inference delays may affect user adoption.  

## Future Improvements
- Improve contextual PII detection and multilingual recognition.   

- Strengthen memory protection and temporary data handling.  

- Enhance placeholder validation and response restoration.  

- Simplify installation and local model management.  

- Explore WebGPU and ONNX for browser-based inference.  

- Introduce enterprise policy management and broader usability testing.  
