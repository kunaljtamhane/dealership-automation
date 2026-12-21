import logging

from src.listing_dom import LISTING_ROOTS

from playwright.sync_api import Page


logger = logging.getLogger("dealership_automation")


def discover_vehicle_cards(page: Page) -> list[dict]:
    """Discover individual vehicle containers using VINs."""

    logger.info("Starting individual vehicle discovery")

    vehicles = page.evaluate(
        r"""
        () => {
            """ + LISTING_ROOTS + r"""

            const vinPattern =
                /\b[A-HJ-NPR-Z0-9]{17}\b/g;

            const vehicles = new Map();

            const visible = element => {
                const rect = element.getBoundingClientRect();
                const style = window.getComputedStyle(element);

                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    style.display !== "none" &&
                    style.visibility !== "hidden"
                );
            };

            const validVin = vin => (
                /^[A-HJ-NPR-Z0-9]{17}$/.test(vin) &&
                /[A-Z]/.test(vin) &&
                /\d/.test(vin)
            );

            const describeElement = element => ({
                tag: element.tagName.toLowerCase(),
                text: (element.innerText || "")
                    .trim()
                    .slice(0, 150),
                href: element.href || "",
                role: element.getAttribute("role") || "",
                aria_label:
                    element.getAttribute("aria-label") || "",
                class_name:
                    element.getAttribute("class") || "",
                cursor:
                    window.getComputedStyle(element).cursor,
                onclick:
                    element.hasAttribute("onclick")
            });

            const processVehicle = (vin, element) => {

                if (
                    !validVin(vin) ||
                    vehicles.has(vin) ||
                    !visible(element)
                ) {
                    return;
                }

                let current = element;
                let bestContainer = element;

                // Walk up the DOM looking for a container
                // holding information about a single vehicle.
                for (let depth = 0; depth < 10; depth++) {

                    if (
                        !current ||
                        current === root ||
                        current === document.body
                    ) {
                        break;
                    }

                    const text = current.innerText || "";

                    const foundVins = new Set(
                        (text.match(vinPattern) || [])
                            .filter(validVin)
                    );

                    const attributeVins = Array.from(
                        current.querySelectorAll("[data-vin]")
                    ).map(item =>
                        (item.getAttribute("data-vin") || "")
                            .trim()
                            .toUpperCase()
                    );

                    for (const value of attributeVins) {
                        if (validVin(value)) {
                            foundVins.add(value);
                        }
                    }

                    // Stop before reaching a container
                    // containing multiple vehicles.
                    if (foundVins.size > 1) {
                        break;
                    }

                    if (
                        text.length > 20 &&
                        text.length < 4000
                    ) {
                        bestContainer = current;
                    }

                    current = current.parentElement;
                }

                const container = bestContainer;

                const text = container.innerText || "";

                const interactive = Array.from(
                    container.querySelectorAll(
                        'a[href], button, [role="button"], ' +
                        '[role="link"], [onclick], [tabindex="0"]'
                    )
                )
                    .filter(visible)
                    .slice(0, 20)
                    .map(describeElement);

                if (
                    container.matches(
                        'a[href], button, [role="button"], ' +
                        '[role="link"], [onclick], [tabindex="0"]'
                    )
                ) {
                    interactive.unshift(
                        describeElement(container)
                    );
                }

                const pointerElements = Array.from(
                    container.querySelectorAll("*")
                )
                    .filter(item =>
                        visible(item) &&
                        window.getComputedStyle(item).cursor
                            === "pointer"
                    )
                    .slice(0, 10)
                    .map(describeElement);

                const stockMatch = text.match(
                    /\bstock\s*(?:number|no\.?|#|:)\s*[:#]?\s*([A-Z0-9-]{4,})/i
                );

                const priceMatch = text.match(
                    /\$\s?\d{1,3}(?:,\d{3})+/
                );

                const yearMatch = text.match(
                    /\b20[2-3]\d\b/
                );

                vehicles.set(vin, {
                    vin: vin,
                    card_uuid: container.getAttribute("data-uuid") || "",
                    stock_number:
                        stockMatch ? stockMatch[1] : "",
                    price:
                        priceMatch ? priceMatch[0] : "",
                    year:
                        yearMatch ? yearMatch[0] : "",
                    text:
                        text.trim().slice(0, 600),
                    availability_text: text.trim(),
                    container:
                        describeElement(container),
                    interactive_elements:
                        interactive,
                    pointer_elements:
                        pointerElements,
                    html_preview:
                        container.outerHTML.slice(0, 1200)
                });
            };

            // Discover VINs present in text nodes.
            for (const scope of roots) {
                const walker = document.createTreeWalker(
                    scope,
                    NodeFilter.SHOW_TEXT
                );

                let node;

                while ((node = walker.nextNode())) {

                    const parent = node.parentElement;

                    if (
                        !parent ||
                        parent.closest(
                            "script, style, noscript, template"
                        )
                    ) {
                        continue;
                    }

                    const matches =
                        (node.textContent || "").match(vinPattern)
                        || [];

                    for (const vin of matches) {
                        processVehicle(vin, parent);
                    }
                }

            }

            // Discover VINs present in HTML attributes.
            for (const element of listingElements(
                "[data-vin]"
            )) {
                const vin = (
                    element.getAttribute("data-vin") || ""
                ).trim().toUpperCase();

                processVehicle(vin, element);
            }

            // Some listings expose VINs only in the detail page links.
            if (vehicles.size === 0) {
                const detailPath =
                    /\/(?:inventory\/new-|vehicle-details\/|vehicledetails\/|vdp\/|new\/)/i;
                const excluded =
                    /(?:^|[^a-z0-9])(?:used|pre[-_ ]?owned|certified|cpo|window[-_ ]?sticker|carfax|autocheck|compare|print|share|test[-_ ]?drive)(?:$|[^a-z0-9])/i;
                const urlVin =
                    /(?<![A-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])/g;

                for (const link of listingElements("a[href]")) {
                    if (!visible(link) || link.closest("header, nav, footer")) {
                        continue;
                    }

                    let url, path;
                    try {
                        url = new URL(link.href, window.location.href);
                        path = decodeURIComponent(url.pathname);
                    } catch {
                        continue;
                    }

                    if (
                        !["http:", "https:"].includes(url.protocol) ||
                        url.origin !== window.location.origin ||
                        url.username || url.password ||
                        !detailPath.test(path) || /\.pdf$/i.test(path)
                    ) {
                        continue;
                    }

                    const description = describeElement(link);
                    const title = description.text + " " + description.aria_label;
                    const sources = [path];
                    const conditions = [path, title];
                    for (const [key, value] of url.searchParams) {
                        if (/^(vin|vehicle_?vin)$/i.test(key)) {
                            sources.push(value);
                        }
                        if (/^(type|condition|vehicle_?condition)$/i.test(key)) {
                            conditions.push(value);
                        }
                    }
                    if (conditions.some(value => excluded.test(value))) {
                        continue;
                    }

                    const matches = new Set(
                        (sources.join(" ").toUpperCase().match(urlVin) || [])
                            .filter(validVin)
                    );
                    if (matches.size !== 1) {
                        continue;
                    }

                    const [vin] = matches;
                    if (vehicles.has(vin)) {
                        continue;
                    }

                    // A link alone cannot reliably identify nearby stock or price.
                    vehicles.set(vin, {
                        vin,
                        stock_number: "",
                        price: "",
                        year: (path.match(/\b20[2-3]\d\b/) || [""])[0],
                        text: title.trim(),
                        container: description,
                        interactive_elements: [description],
                        pointer_elements: [],
                        html_preview: link.outerHTML.slice(0, 1200),
                        discovery_source: "detail_url"
                    });
                }
            }

            return Array.from(vehicles.values());
        }
        """
    )

    if vehicles and vehicles[0].get("discovery_source") == "detail_url":
        logger.info("Discovered vehicles from detail URLs")
    elif not vehicles:
        logger.warning("No eligible VINs found in card text, data-vin or detail URLs")

    logger.info(
        "Individual vehicles discovered: %d",
        len(vehicles),
    )

    return vehicles


def display_vehicle_diagnostics(
    vehicles: list[dict],
) -> None:
    """Display information about discovered vehicle cards."""

    logger.info("=" * 65)
    logger.info("INDIVIDUAL VEHICLE DISCOVERY")
    logger.info("=" * 65)

    if not vehicles:
        logger.warning(
            "No individual vehicles discovered"
        )
        return

    logger.info(
        "Total unique vehicles: %d",
        len(vehicles),
    )

    # Preview the first five vehicles.
    for index, vehicle in enumerate(
        vehicles[:5],
        start=1,
    ):

        logger.info("-" * 65)

        logger.info(
            "Vehicle %d",
            index,
        )

        logger.info(
            "VIN: %s",
            vehicle["vin"],
        )

        logger.info(
            "Stock number: %s",
            vehicle["stock_number"] or "Unknown",
        )

        logger.info(
            "Price: %s",
            vehicle["price"] or "Unknown",
        )

        logger.info(
            "Year: %s",
            vehicle["year"] or "Unknown",
        )

        logger.info(
            "Container tag: %s",
            vehicle["container"]["tag"],
        )

        logger.info(
            "Container class: %s",
            vehicle["container"]["class_name"],
        )

        logger.info(
            "Container cursor: %s",
            vehicle["container"]["cursor"],
        )

        logger.info(
            "Interactive elements: %d",
            len(vehicle["interactive_elements"]),
        )

    # Detailed inspection of the first vehicle.
    first_vehicle = vehicles[0]

    logger.info("=" * 65)
    logger.info("FIRST VEHICLE DETAILED INSPECTION")
    logger.info("=" * 65)

    logger.info(
        "Vehicle text:\n%s",
        first_vehicle["text"],
    )

    logger.info("-" * 65)
    logger.info("INTERACTIVE ELEMENTS")
    logger.info("-" * 65)

    for index, element in enumerate(
        first_vehicle["interactive_elements"],
        start=1,
    ):

        logger.info(
            "Element %d | Tag: %s | Text: %s",
            index,
            element["tag"],
            element["text"],
        )

        logger.info(
            "Href: %s",
            element["href"],
        )

        logger.info(
            "ARIA label: %s",
            element["aria_label"],
        )

        logger.info(
            "Class: %s",
            element["class_name"],
        )

        logger.info(
            "Role: %s | Cursor: %s",
            element["role"],
            element["cursor"],
        )

    logger.info("-" * 65)
    logger.info("POINTER ELEMENTS")
    logger.info("-" * 65)

    for element in first_vehicle["pointer_elements"]:

        logger.info(
            "Tag: %s | Text: %s | Class: %s",
            element["tag"],
            element["text"],
            element["class_name"],
        )

    logger.info("-" * 65)
    logger.info("VEHICLE HTML PREVIEW")
    logger.info("-" * 65)

    logger.info(
        "%s",
        first_vehicle["html_preview"],
    )

    logger.info("=" * 65)


def inspect_cookie_controls(page: Page) -> None:
    """Inspect possible cookie notice close controls."""

    logger.info("=" * 65)
    logger.info("COOKIE NOTICE INSPECTION")
    logger.info("=" * 65)

    for frame in page.frames:

        try:
            controls = frame.evaluate(
                r"""
                () => {
                    const candidates = Array.from(
                        document.querySelectorAll(
                            'button, [role="button"], ' +
                            '[aria-label], [title]'
                        )
                    );

                    return candidates.filter(element => {

                        const rect =
                            element.getBoundingClientRect();

                        if (
                            rect.width === 0 ||
                            rect.height === 0
                        ) {
                            return false;
                        }

                        const label = [
                            element.getAttribute("aria-label"),
                            element.getAttribute("title"),
                            element.innerText,
                            element.getAttribute("class"),
                            element.id
                        ].filter(Boolean).join(" ");

                        return (
                            /close|dismiss|cookie|consent|×|✕/i
                                .test(label)
                        );
                    })
                    .slice(0, 15)
                    .map(element => ({
                        tag: element.tagName,
                        text:
                            (element.innerText || "")
                                .slice(0, 80),
                        aria_label:
                            element.getAttribute("aria-label")
                            || "",
                        class_name:
                            element.getAttribute("class")
                            || "",
                        id: element.id || "",
                        html:
                            element.outerHTML.slice(0, 350)
                    }));
                }
                """
            )

            if controls:

                logger.info(
                    "Frame: %s",
                    frame.url,
                )

                for control in controls:

                    logger.info(
                        "Possible close control: %s",
                        control["html"],
                    )

        except Exception as exc:
            logger.debug(
                "Could not inspect frame: %s",
                exc,
            )

    logger.info("=" * 65)
