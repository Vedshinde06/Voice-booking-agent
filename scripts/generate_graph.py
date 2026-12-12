"""Generate LangGraph workflow diagram with full edge structure."""
import asyncio
import sys
from langgraph.checkpoint.memory import InMemorySaver
from app.agents.graph import create_booking_graph, booking_graph


async def generate_diagram():
    """Generate and save the graph diagram."""
    # Use InMemorySaver for diagram generation (no DB required)
    graph = booking_graph
    
    if graph is None:
        print("Graph not initialized. Creating with in-memory checkpointer...")
        checkpointer = InMemorySaver()
        graph = create_booking_graph(checkpointer)
    
    try:
        # Get the graph structure for Mermaid
        mermaid_graph = await graph.aget_graph()
        
        # Draw Mermaid PNG (returns bytes, not a coroutine)
        mermaid_png = mermaid_graph.draw_mermaid_png()
        
        # Save PNG
        with open("docs/booking_agent_graph.png", "wb") as f:
            f.write(mermaid_png)
        print("Saved docs/booking_agent_graph.png")
        
        # Also save Mermaid source
        mermaid_text = mermaid_graph.draw_mermaid()
        with open("docs/booking_agent_graph.mmd", "w") as f:
            f.write(mermaid_text)
        print("Saved docs/booking_agent_graph.mmd")
        print("\nMermaid diagram:")
        print(mermaid_text)
        
        # Try to get more detailed structure
        print("\n--- Full Graph Structure ---")
        print(f"Nodes: {list(graph.nodes.keys())}")
        
        # Check if we can get edges from the graph
        try:
            # Get the underlying Pregel graph
            pregel = graph
            if hasattr(pregel, 'graph'):
                print(f"Pregel graph nodes: {pregel.graph.nodes}")
            if hasattr(pregel, 'edges'):
                print(f"Pregel edges: {pregel.edges}")
        except Exception as e:
            print(f"Could not get Pregel structure: {e}")
        
    except Exception as e:
        print(f"Error generating diagram: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(generate_diagram())