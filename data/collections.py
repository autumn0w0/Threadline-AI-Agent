"""MongoDB collection names, in one place (pipelines/db_creation.py creates them)."""
USERS = "users"
ITEMS = "closet_items"
DRAFTS = "closet_drafts"
REQUESTS = "recommendation_requests"
RESULTS = "recommendation_results"
FOUND = "found_items"
EVENTS = "feedback_events"

# LangGraph conversation state, created by the MongoDB checkpointer itself
CHECKPOINTS = "outfit_checkpoints"
CHECKPOINT_WRITES = "outfit_checkpoint_writes"
