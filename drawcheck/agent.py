"""Optional: a LangGraph agent over the parts graph, using Azure OpenAI.

The agent gets read-only tools only, so it can look things up but never
change data. Not used by the offline demo.

Needs: pip install langgraph langchain-openai
Env:   AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, AZURE_OPENAI_DEPLOYMENT
Run:   python -m drawcheck.agent "which drawings use part BRG-6205?"
"""
import os
import sys


def build_agent(graph):
    from langchain_core.tools import tool
    from langchain_openai import AzureChatOpenAI
    from langgraph.prebuilt import create_react_agent

    @tool
    def drawings_using(part_no: str, revision: str = "") -> list:
        """List drawings that use a part number, optionally only at one drawing revision."""
        return graph.drawings_using(part_no, revision or None)

    @tool
    def parts_on_drawing(drawing_no: str) -> dict:
        """List part numbers and quantities shown on one drawing."""
        return {graph.parts[k]["part_no"]: q for k, q in graph.parts_of(drawing_no).items()}

    llm = AzureChatOpenAI(azure_deployment=os.environ["AZURE_OPENAI_DEPLOYMENT"],
                          api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21"),
                          temperature=0)
    prompt = ("You answer questions about engineering drawings and their parts. "
              "Use the tools for every fact and name the drawing numbers you used. "
              "If the tools return nothing, say so.")
    return create_react_agent(llm, [drawings_using, parts_on_drawing], prompt=prompt)


if __name__ == "__main__":
    from .pipeline import build_graph
    graph, _ = build_graph()
    agent = build_agent(graph)
    result = agent.invoke({"messages": [("user", " ".join(sys.argv[1:]))]})
    print(result["messages"][-1].content)
