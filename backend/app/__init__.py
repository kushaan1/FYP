"""FYP Graph Query backend.

Baseline pipeline (no optimiser yet):

    natural language -> LLM Text2Cypher (unoptimised)
                     -> read-only validation
                     -> [optimiser seam: identity for now]
                     -> Neo4j execution
                     -> table / graph results
                     -> natural-language answer
"""
