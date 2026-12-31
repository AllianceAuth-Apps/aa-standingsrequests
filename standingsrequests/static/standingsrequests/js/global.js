/* Global JS functions */

/**
 * Show the tab again that was open when the user last visited this page.
 * Tabs can be links or buttons.
 * @param {string} appID - ID of the app, used for the storage key
 * @param {string} pageID - ID of the page, used for the storage key
 */
function rememberLastTab(appID, pageID) {
    const key = `${appID}-${pageID}-rememberLastTab`;
    const getTarget = (tab) => tab.dataset.bsTarget ?? tab.getAttribute("href");
    const tabs = Array.from(
        document.querySelectorAll('[data-bs-toggle="tab"]')
    );

    for (const tab of tabs) {
        tab.addEventListener("shown.bs.tab", () => {
            localStorage.setItem(key, getTarget(tab));
        });
    }

    const lastTarget = localStorage.getItem(key);
    const lastTab = tabs.find((tab) => getTarget(tab) === lastTarget);
    if (lastTab) bootstrap.Tab.getOrCreateInstance(lastTab).show();
}

/**
 * Copy the text of an element with the class "copy_to_clipboard" on click.
 * Also works for elements that are added to the page later.
 */
function enableCopyToClipboard() {
    document.addEventListener("click", (event) => {
        const element = event.target.closest(".copy_to_clipboard");
        if (!element) return;
        navigator.clipboard.writeText(element.dataset.text).catch(() => {
            console.error("Failed to copy to clipboard");
        });
    });
}

/* renders standing columns for datatables */
function renderStanding ( data, type, row ) {
    if ( type !== "display" ) {
        return data;
    }
    else {
        let symbol;
        let style;

        if (data < -5) {
            symbol = "fas fa-minus-square fa-fw fa-lg";
            style = "color:#e5383b;";
        } else if (data < 0) {
            symbol = "fas fa-minus-square fa-fw fa-lg";
            style = "color:#d9660a;";
        } else if (data === 0) {
            symbol = "fas fa-equals fa-fw fa-lg";
            style = "background:#878787; color:white; font-size:75%";
        } else if (data <= 5) {
            symbol = "fas fa-plus-square fa-fw fa-lg";
            style = "color:#1a8bc4;";
        } else {
            symbol = "fas fa-plus-square fa-fw fa-lg";
            style = "color:#4f74f2;";
        }
        return `<i class="${symbol}" style="${style};" title="${data}"></i>`
    }
}
