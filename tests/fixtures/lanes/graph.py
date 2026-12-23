"""Connections are ordered pairs of lane names."""


def remove_lanes(links, removed):
    """Keep the remaining connections in order. Preserve the previous snapshot."""
    gone = set(removed)
    return [edge for edge in links if edge[0] not in gone]
