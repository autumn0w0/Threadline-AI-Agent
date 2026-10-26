from functools import lru_cache

import weaviate

from helper.settings import settings


@lru_cache
def get_weaviate_client():
    """Connect to the configured Weaviate instance on first use."""
    if settings.weaviate_api_key:
        return weaviate.connect_to_weaviate_cloud(
            cluster_url=settings.weaviate_url,
            auth_credentials=weaviate.auth.AuthApiKey(settings.weaviate_api_key),
        )
    return weaviate.connect_to_local(
        host=settings.weaviate_url.removeprefix("http://").removeprefix("https://").split(":")[0],
        port=int(settings.weaviate_url.rsplit(":", 1)[-1]),
    )

