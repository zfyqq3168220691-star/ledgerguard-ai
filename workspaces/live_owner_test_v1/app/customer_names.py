"""Display aliases for the frozen synthetic review fixture, keyed by customer ID."""
ALIASES = {
    'C-c22b516372cd1d00': '松岚家居',
    'C-58219542b9321b11': '闻屿文具',
    'C-f4050d3edcfc5e3b': '霁野商贸',
    'C-f52f4e238046d022': '石汀户外',
    'C-85cab8c5ab5769bf': '溪禾日用',
    'C-2483f4e559690d47': '栖枝服饰',
    'C-9292d86414240db4': '晴汀玩具',
    'C-b3ffd22e74986ce6': '青浦百货',
    'C-9266c2deee7c64c0': '云榭文创',
    'C-2df1e89a22e63321': '拾杉家居',
    'C-6d0446e5892ae8e1': '禾汀商贸',
    'C-f77f86c772f77374': '星岚运动',
    'C-88a77030377777bf': '禾象服饰',
    'C-22373fac9801d4c4': '青屿文创',
    'C-ad4c931a088236eb': '泊岚个护',
    'C-8469d26904694252': '澄野家居',
    'C-2b69a250b0f93d7b': '北栖户外',
    'C-6e0e1244258e7c6e': '远川商贸',
}


def display_name(customer):
    return ALIASES.get(customer['object_id'], customer['data']['name'])


def matches(query):
    return [ident for ident, name in ALIASES.items() if query.casefold() in name.casefold()]
