"""배관 LangGraph 노드 목록 확인(프로젝트 venv에서 실행)."""
#  cd repo && .\\.venv\\Scripts\\activate  후:
#  set PYTHONPATH=. && py scripts/print_piping_graph.py

def main() -> None:
    from backend.services.graph.review_graph import piping_review_graph

    g = piping_review_graph
    try:
        gr = g.get_graph()
        print("piping_review_graph nodes:", list(gr.nodes.keys()))
        print("edges:", gr.edges)
    except Exception as e:
        print("graph introspect:", e)


if __name__ == "__main__":
    try:
        main()
    except ModuleNotFoundError as e:
        print("venv + PYTHONPATH=.(프로젝트 루트)에서 실행하세요:", e)
