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
            style = "color:#930404;";
        } else if (data < 0) {
            symbol = "fas fa-minus-square fa-fw fa-lg";
            style = "color:#c34704;";
        } else if (data === 0) {
            symbol = "fas fa-equals fa-fw fa-lg";
            style = "background:#878787; color:white; font-size:75%";
        } else if (data <= 5) {
            symbol = "fas fa-plus-square fa-fw fa-lg";
            style = "color:#2a64c3;";
        } else {
            symbol = "fas fa-plus-square fa-fw fa-lg";
            style = "color:#042177;";
        }
        return `<i class="${symbol}" style="${style};" title="${data}"></i>`
    }
}
