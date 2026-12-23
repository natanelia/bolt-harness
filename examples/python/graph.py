def remove_links(links, gone):
    return [(src, dst) for src, dst in links if src not in gone]
