"""
My Desk AI - Streamlit Dashboard
Phase 2: MVP Dashboard Implementation

This module provides the Streamlit UI for interacting with AI agent swarms.
"""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Lock
import streamlit as st
from dotenv import load_dotenv
from crewai import Crew
from llm_wrapper import LiteLLMWrapper
from agents import create_test_agent
from tasks import create_test_task
from smart_router import route_model
from decision_engine import get_decision_engine
from agent_orchestrator import get_orchestrator
from error_handling_cascades import get_error_handler
from crewai.events.base_event_listener import BaseEventListener
from crewai.events.types.llm_events import LLMStreamChunkEvent
from crewai.events.types.agent_events import (
    AgentExecutionStartedEvent,
    AgentExecutionCompletedEvent,
    AgentExecutionErrorEvent,
)
from crewai.events.types.task_events import (
    TaskStartedEvent,
    TaskCompletedEvent,
    TaskFailedEvent,
)
from crewai.events.types.tool_usage_events import (
    ToolUsageStartedEvent,
    ToolUsageFinishedEvent,
    ToolUsageErrorEvent,
)


def load_keys_from_env():
    """Load API keys from .env file if it exists."""
    load_dotenv()
    keys = {
        "gemini": os.getenv("GEMINI_API_KEY", "").strip('"').strip("'"),
        "openai": os.getenv("OPENAI_API_KEY", "").strip('"').strip("'"),
    }
    return keys


# Initialize session state
if "api_keys" not in st.session_state:
    # Try to load from .env file first
    env_keys = load_keys_from_env()
    st.session_state.api_keys = {
        "gemini": env_keys.get("gemini", ""),
        "openai": env_keys.get("openai", ""),
    }

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

if "current_model" not in st.session_state:
    st.session_state.current_model = "gpt-3.5-turbo"


class StreamlitStreamListener(BaseEventListener):
    """Event listener to capture all crew events for Streamlit display."""

    def __init__(self):
        self._state_lock = Lock()
        self._session_lock = Lock()
        self.stream_container = None
        self.log_container = None
        self.accumulated_text = ""
        self.activity_log = []
        self._rendered_text = ""
        self._rendered_log_count = 0
        self._active = False
        super().__init__()

    @contextmanager
    def session(self, stream_container, log_container=None):
        """Attach one Streamlit run without registering another event listener."""
        with self._session_lock:
            with self._state_lock:
                self.stream_container = stream_container
                self.log_container = log_container
                self.accumulated_text = ""
                self.activity_log = []
                self._rendered_text = ""
                self._rendered_log_count = 0
                self._active = True
            try:
                yield self
            finally:
                self.render_pending()
                with self._state_lock:
                    self._active = False
                    self.stream_container = None
                    self.log_container = None

    def render_pending(self):
        """Render queued event state from Streamlit's script thread."""
        with self._state_lock:
            if not self._active:
                return
            stream_container = self.stream_container
            log_container = self.log_container
            text = self.accumulated_text
            entries = list(self.activity_log[-20:])
            should_render_text = bool(text and text != self._rendered_text)
            should_render_log = bool(
                log_container and len(self.activity_log) != self._rendered_log_count
            )
            if should_render_text:
                self._rendered_text = text
            if should_render_log:
                self._rendered_log_count = len(self.activity_log)

        if should_render_text and stream_container:
            stream_container.markdown(text)
        if should_render_log:
            icons = {"success": "✅", "error": "❌", "info": "ℹ️"}
            rendered = [
                f"{icons.get(entry['level'], 'ℹ️')} {entry['message']}\n\n---\n"
                for entry in entries
            ]
            log_container.markdown("\n".join(rendered))

    def setup_listeners(self, event_bus):
        """Register Streamlit callbacks with CrewAI's event bus."""

        @event_bus.on(LLMStreamChunkEvent)
        def on_llm_stream_chunk(source, event):
            self._on_llm_stream_chunk(event)

        @event_bus.on(AgentExecutionStartedEvent)
        def on_agent_execution_started(source, event):
            self._on_agent_execution_started(event)

        @event_bus.on(AgentExecutionCompletedEvent)
        def on_agent_execution_completed(source, event):
            self._on_agent_execution_completed(event)

        @event_bus.on(AgentExecutionErrorEvent)
        def on_agent_execution_error(source, event):
            self._on_agent_execution_error(event)

        @event_bus.on(TaskStartedEvent)
        def on_task_started(source, event):
            self._on_task_started(event)

        @event_bus.on(TaskCompletedEvent)
        def on_task_completed(source, event):
            self._on_task_completed(event)

        @event_bus.on(TaskFailedEvent)
        def on_task_failed(source, event):
            self._on_task_failed(event)

        @event_bus.on(ToolUsageStartedEvent)
        def on_tool_usage_started(source, event):
            self._on_tool_usage_started(event)

        @event_bus.on(ToolUsageFinishedEvent)
        def on_tool_usage_finished(source, event):
            self._on_tool_usage_finished(event)

        @event_bus.on(ToolUsageErrorEvent)
        def on_tool_usage_error(source, event):
            self._on_tool_usage_error(event)

    def _add_log_entry(self, message: str, level: str = "info"):
        """Queue an activity entry without calling Streamlit from a worker."""
        with self._state_lock:
            if self._active:
                self.activity_log.append({"message": message, "level": level})

    # --- Override the abstract methods from BaseEventListener ---

    def _on_llm_stream_chunk(self, event: LLMStreamChunkEvent):
        """Handle each streaming chunk for the final answer."""
        with self._state_lock:
            if self._active and event.chunk:
                self.accumulated_text += event.chunk

    def _on_agent_execution_started(self, event: AgentExecutionStartedEvent):
        """Handle when an agent starts executing."""
        agent_name = getattr(event.agent, "role", "Unknown Agent")
        task_desc = getattr(event.task, "description", "their task")[:70]
        message = f"🤖 **{agent_name}** started working on:\n*{task_desc}...*"
        self._add_log_entry(message, "info")

    def _on_agent_execution_completed(self, event: AgentExecutionCompletedEvent):
        """Handle when an agent completes execution."""
        agent_name = getattr(event.agent, "role", "Unknown Agent")
        output_preview = (
            str(event.output)[:100] + "..."
            if len(str(event.output)) > 100
            else str(event.output)
        )
        message = (
            f"✅ **{agent_name}** completed task.\n*Output preview: {output_preview}*"
        )
        self._add_log_entry(message, "success")

    def _on_agent_execution_error(self, event: AgentExecutionErrorEvent):
        """Handle when an agent encounters an error."""
        agent_name = getattr(event.agent, "role", "Unknown Agent")
        message = f"❌ **{agent_name}** encountered an error: {event.error}"
        self._add_log_entry(message, "error")

    def _on_task_started(self, event: TaskStartedEvent):
        """Handle when a task starts."""
        task_name = getattr(event.task, "description", "Unknown Task")[:100]
        message = f"📋 Task started: *{task_name}...*"
        self._add_log_entry(message, "info")

    def _on_task_completed(self, event: TaskCompletedEvent):
        """Handle when a task completes."""
        task_name = getattr(event.task, "description", "Unknown Task")[:100]
        output_preview = (
            str(event.output)[:100] + "..."
            if len(str(event.output)) > 100
            else str(event.output)
        )
        message = f"✅ Task completed: *{task_name}...*\n*Output: {output_preview}*"
        self._add_log_entry(message, "success")

    def _on_task_failed(self, event: TaskFailedEvent):
        """Handle when a task fails."""
        task_name = getattr(event.task, "description", "Unknown Task")[:100]
        message = f"❌ Task failed: *{task_name}...*\n*Error: {event.error}*"
        self._add_log_entry(message, "error")

    def _on_tool_usage_started(self, event: ToolUsageStartedEvent):
        """Handle when a tool execution starts."""
        agent_role = event.agent_role or "Unknown Agent"
        tool_name = event.tool_name
        tool_args = str(event.tool_args)[:100] if event.tool_args else "No args"
        message = f"🔧 **{agent_role}** using tool: `{tool_name}`\n*Input: {tool_args}*"
        self._add_log_entry(message, "info")

    def _on_tool_usage_finished(self, event: ToolUsageFinishedEvent):
        """Handle when a tool execution completes."""
        agent_role = event.agent_role or "Unknown Agent"
        tool_name = event.tool_name
        output_preview = (
            str(event.output)[:100] + "..."
            if len(str(event.output)) > 100
            else str(event.output)
        )
        cache_status = " (cached)" if event.from_cache else ""
        message = f"✅ **{agent_role}** finished using `{tool_name}`{cache_status}\n*Output: {output_preview}*"
        self._add_log_entry(message, "success")

    def _on_tool_usage_error(self, event: ToolUsageErrorEvent):
        """Handle when a tool execution encounters an error."""
        agent_role = event.agent_role or "Unknown Agent"
        tool_name = event.tool_name
        error_msg = str(event.error)[:200]
        message = f"❌ **{agent_role}** error with tool `{tool_name}`: {error_msg}"
        self._add_log_entry(message, "error")


_stream_listener = None
_stream_listener_lock = Lock()


def get_stream_listener():
    """Return the process-wide listener so event handlers never accumulate."""
    global _stream_listener
    if _stream_listener is None:
        with _stream_listener_lock:
            if _stream_listener is None:
                _stream_listener = StreamlitStreamListener()
    return _stream_listener


def render_settings_sidebar():
    """Render the settings sidebar for API key management."""
    with st.sidebar:
        st.title("Settings")

        st.markdown("### API Keys")

        # Check if .env file exists and offer to load from it
        env_file_exists = os.path.exists(".env")
        if (
            env_file_exists
            and not st.session_state.api_keys.get("openai")
            and not st.session_state.api_keys.get("gemini")
        ):
            if st.button("Load Keys from .env File", use_container_width=True):
                env_keys = load_keys_from_env()
                st.session_state.api_keys["gemini"] = env_keys.get("gemini", "")
                st.session_state.api_keys["openai"] = env_keys.get("openai", "")
                st.rerun()
            st.info(
                "Found .env file. Click above to load keys, or enter manually below."
            )
        elif env_file_exists:
            st.success("Keys loaded from .env file")
        else:
            st.info(
                "Enter your API keys below. Keys are stored securely in session state."
            )

        # Gemini API Key
        gemini_key = st.text_input(
            "Google Gemini API Key",
            value=st.session_state.api_keys["gemini"],
            type="password",
            help="Get your key from https://aistudio.google.com/app/apikey",
            key="gemini_key_input",
        )

        # OpenAI API Key
        openai_key = st.text_input(
            "OpenAI API Key",
            value=st.session_state.api_keys["openai"],
            type="password",
            help="Get your key from https://platform.openai.com/api-keys",
            key="openai_key_input",
        )

        # Save keys to session state
        if gemini_key != st.session_state.api_keys["gemini"]:
            st.session_state.api_keys["gemini"] = gemini_key
            st.rerun()

        if openai_key != st.session_state.api_keys["openai"]:
            st.session_state.api_keys["openai"] = openai_key
            st.rerun()

        # Model selection
        st.markdown("### Model Selection")
        available_models = []
        # OpenAI
        if st.session_state.api_keys["openai"]:
            available_models.append("gpt-3.5-turbo")
        # Gemini support via litellm
        if st.session_state.api_keys["gemini"]:
            available_models.append("gemini/gemini-1.5-flash")

        if available_models:
            # Default to OpenAI if available, otherwise first available
            default_index = 0
            if st.session_state.current_model not in available_models:
                st.session_state.current_model = available_models[0]
            else:
                default_index = available_models.index(st.session_state.current_model)

            selected_model = st.selectbox(
                "Select Model",
                options=available_models,
                index=default_index,
                help="Choose which LLM to use for agent responses.",
            )
            st.session_state.current_model = selected_model
        else:
            st.warning("Please add at least one API key to continue.")
            st.session_state.current_model = None

        # Info about Gemini
        if (
            st.session_state.api_keys["gemini"]
            and not st.session_state.api_keys["openai"]
        ):
            st.info("Gemini key detected. Gemini support is available via litellm.")

        # Clear chat button
        st.markdown("---")
        if st.button("Clear Chat History", use_container_width=True):
            st.session_state.chat_history = []
            st.rerun()

        # Status indicator
        st.markdown("---")
        st.markdown("### Status")
        if st.session_state.api_keys["openai"] or st.session_state.api_keys["gemini"]:
            st.success("Ready")
        else:
            st.error("No API keys configured")


def render_chat_interface():
    """Render the main chat interface."""
    st.title("My Desk AI")
    st.markdown(
        "Chat with your AI agent swarm. Enter a task below and watch the agents work."
    )

    # Display chat history or empty state
    if not st.session_state.chat_history:
        # Empty state
        st.markdown("---")
        with st.container():
            st.markdown("### Get Started")
            st.markdown("""
            **Simple Questions**: Ask anything and get a direct answer.
            
            **File Analysis**: Ask to read or analyze files (e.g., "Read app.py and analyze the code").
            
            **Code Review**: Request code analysis (e.g., "Review the agents.py file for best practices").
            
            **Complex Tasks**: The agent swarm will automatically coordinate multiple agents for complex requests.
            """)
        st.markdown("---")
    else:
        # Display chat history
        for message in st.session_state.chat_history:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

    # Chat input
    if prompt := st.chat_input("Enter your task or question..."):
        # Add user message to history
        st.session_state.chat_history.append({"role": "user", "content": prompt})

        # Display user message
        with st.chat_message("user"):
            st.markdown(prompt)

        # Check if API keys are configured
        if not st.session_state.current_model:
            with st.chat_message("assistant"):
                st.error(
                    "Please configure at least one API key in the Settings sidebar to continue."
                )
            return

        # Process the request
        process_user_request(prompt)


def process_user_request(prompt: str):
    """Process a user request by creating and running a crew."""
    with st.chat_message("assistant"):
        # Set up API keys in environment (litellm reads from environment variables)
        if st.session_state.api_keys["gemini"]:
            os.environ["GEMINI_API_KEY"] = st.session_state.api_keys["gemini"]
        if st.session_state.api_keys["openai"]:
            os.environ["OPENAI_API_KEY"] = st.session_state.api_keys["openai"]

        # Create activity log container (expander for agent work visibility)
        log_expander = st.expander("🔍 Agent Activity Log", expanded=True)
        with log_expander:
            log_container = st.empty()
            log_container.info("Waiting for agent activity...")

        # Create stream container for real-time output
        stream_placeholder = st.empty()

        try:
            with st.spinner("Processing your request..."):
                # Validate model selection
                if not st.session_state.current_model:
                    raise ValueError(
                        "No model selected. Please configure API keys and select a model."
                    )

                # Smart router: select best model based on prompt
                available_models = []
                if st.session_state.api_keys["openai"]:
                    available_models.append("gpt-3.5-turbo")
                if st.session_state.api_keys["gemini"]:
                    available_models.append("gemini/gemini-1.5-flash")

                model_name = route_model(prompt, available_models)

                # Create LLM wrapper (litellm reads API keys from environment variables)
                llm = LiteLLMWrapper(
                    model_name=model_name,
                    temperature=0.7,
                )

                # Use Claude Code decision engine and orchestrator
                decision_engine = get_decision_engine()
                orchestrator = get_orchestrator()
                error_handler = get_error_handler()

                context = {
                    "current_directory": os.getcwd(),
                    "project_type": "python",
                }

                decision = None
                try:
                    # Process request through decision engine
                    decision = decision_engine.process_request(prompt, context=context)

                    # Orchestrate using appropriate agent strategy
                    orchestration = orchestrator.orchestrate_task(
                        prompt, llm, model_name
                    )

                    # Use orchestrated crew
                    crew = orchestration["crew"]

                except Exception as e:
                    # Error handling cascade
                    error_result = error_handler.handle_error(
                        e, context={"prompt": prompt}
                    )

                    if error_result.get("can_continue"):
                        # Fallback to simple agent
                        selected_tools = decision.get("tools", []) if decision else []
                        agent = create_test_agent(
                            llm, model_name=model_name, tools=selected_tools
                        )
                        task = create_test_task(agent, prompt)
                        crew = Crew(agents=[agent], tasks=[task], verbose=True)
                    else:
                        raise

                # CrewAI emits several callbacks from worker threads. Keep one
                # listener for the process and render queued updates only from
                # Streamlit's script thread.
                listener = get_stream_listener()
                with listener.session(stream_placeholder, log_container):
                    with ThreadPoolExecutor(
                        max_workers=1, thread_name_prefix="crew-kickoff"
                    ) as executor:
                        future = executor.submit(crew.kickoff)
                        while not future.done():
                            listener.render_pending()
                            time.sleep(0.05)
                        result = future.result()
                        listener.render_pending()

                # Get final result text - crewai returns the task output
                if hasattr(result, "raw"):
                    final_text = str(result.raw) if result.raw else str(result)
                elif hasattr(result, "output"):
                    final_text = str(result.output) if result.output else str(result)
                else:
                    final_text = str(result)

                # Clean up the response - remove any generic prefixes
                if final_text.startswith(
                    "I am an AI assistant"
                ) or final_text.startswith("I'm an AI assistant"):
                    # Try to extract the actual answer part
                    final_text = (
                        final_text.split(".", 1)[1].strip()
                        if "." in final_text
                        else final_text
                    )

                # Update stream container with final result
                stream_placeholder.markdown(final_text)

                # Add assistant response to chat history
                st.session_state.chat_history.append(
                    {"role": "assistant", "content": final_text}
                )

        except Exception as e:
            error_message = f"Error: {str(e)}"
            stream_placeholder.error(error_message)
            st.session_state.chat_history.append(
                {"role": "assistant", "content": error_message}
            )


def main():
    """Main application entry point."""
    # Configure page
    st.set_page_config(
        page_title="My Desk AI",
        page_icon=None,
        layout="wide",
        initial_sidebar_state="expanded",
    )

    # Render UI components
    render_settings_sidebar()
    render_chat_interface()

    # Footer
    st.markdown("---")
    st.markdown(
        "<div style='text-align: center; color: #666; font-size: 0.9em;'>"
        "Built with Streamlit, CrewAI, and LiteLLM"
        "</div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
