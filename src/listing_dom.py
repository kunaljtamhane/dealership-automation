"""DOM traversal shared by inventory evidence collection and VIN discovery."""

LISTING_ROOTS = """
    const root = document.querySelector('main') || document.body;
    const roots = [root];
    for (const scope of roots) {
        if (scope.shadowRoot) roots.push(scope.shadowRoot);
        for (const el of scope.querySelectorAll('*')) {
            if (el.shadowRoot && !el.closest('nav,header,footer,[hidden]')) {
                roots.push(el.shadowRoot);
            }
        }
    }
    const listingElements = selector =>
        roots.flatMap(scope => Array.from(scope.querySelectorAll(selector)));
"""
