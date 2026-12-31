/* Global JS functions */

/**
* Remember last activated tab when returning back to this page
* @param {string} appID - ID of the app that can be used as key.
* @param {string} pageID - ID of the page that can be used as key.
* @param {string} defaultTab - Name of the default tab to use.
* @param {string} tabID - Name of the default tab to use.
* @throws {TypeError} If one of the parameters is missing or not a string
*/
function rememberLastTab(appID, pageID, defaultTab, tabID = "#myTabs"){
    if (
        typeof appID !== "string" ||
        typeof pageID !== "string" ||
        typeof defaultTab !== "string" ||
        typeof tabID !== "string"
    ) {
        throw new TypeError("All parameters must be strings.");
    }
    const keyLastTab = `${appID}-${pageID}-rememberLastTab`;

    /* remember last activated tab */
    $('a[data-bs-toggle="tab"]').on('shown.bs.tab', function (e) {
        const lastTab = e.target.attributes.href.value;
        localStorage.setItem(keyLastTab, lastTab);
    })

    /* activate last tabs or default */
    const lastTab = localStorage.getItem(keyLastTab);
    const activateTab = lastTab ? lastTab : defaultTab;
    $(`${tabID} a[href="${activateTab}"]`).tab('show');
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
