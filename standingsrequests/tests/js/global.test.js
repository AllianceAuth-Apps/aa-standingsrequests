/* Tests for standingsrequests/static/standingsrequests/js/global.js */

"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, test } = require("node:test");
const vm = require("node:vm");

const GLOBAL_JS = path.join(
    __dirname,
    "../../static/standingsrequests/js/global.js"
);

/** Stand-in for a tab, which is either a link or a button. */
class FakeTab {
    constructor({ href = null, target = null }) {
        this.href = href;
        this.dataset = target ? { bsTarget: target } : {};
        this.isShown = false;
        this._listeners = [];
    }

    getAttribute(name) {
        return name === "href" ? this.href : null;
    }

    addEventListener(name, listener) {
        if (name === "shown.bs.tab") this._listeners.push(listener);
    }

    /** Show this tab, like Bootstrap does after a click. */
    show() {
        this.isShown = true;
        for (const listener of this._listeners) listener({ target: this });
    }
}

/** Stand-in for localStorage. */
class FakeStorage {
    constructor(items = {}) {
        this.items = { ...items };
    }

    getItem(key) {
        return this.items[key] ?? null;
    }

    setItem(key, value) {
        this.items[key] = value;
    }
}

/** Load global.js like a browser script. */
function loadGlobalJs({
    tabs = [],
    localStorage = new FakeStorage(),
    clickListeners = [],
    copied = [],
} = {}) {
    const context = {
        localStorage,
        navigator: {
            clipboard: { writeText: async (text) => copied.push(text) },
        },
        document: {
            addEventListener: (name, listener) => {
                assert.equal(name, "click");
                clickListeners.push(listener);
            },
            querySelectorAll: (selector) => {
                assert.equal(selector, '[data-bs-toggle="tab"]');
                return tabs;
            },
        },
        bootstrap: { Tab: { getOrCreateInstance: (tab) => tab } },
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(GLOBAL_JS, "utf8"), context);
    return context;
}

describe("renderStanding", () => {
    const cases = [
        { value: -10, icon: "fa-minus-square", color: "color:#e5383b" },
        { value: -5.1, icon: "fa-minus-square", color: "color:#e5383b" },
        { value: -5, icon: "fa-minus-square", color: "color:#d9660a" },
        { value: -0.1, icon: "fa-minus-square", color: "color:#d9660a" },
        { value: 0, icon: "fa-equals", color: "background:#878787" },
        { value: 0.1, icon: "fa-plus-square", color: "color:#1a8bc4" },
        { value: 5, icon: "fa-plus-square", color: "color:#1a8bc4" },
        { value: 5.1, icon: "fa-plus-square", color: "color:#4f74f2" },
        { value: 10, icon: "fa-plus-square", color: "color:#4f74f2" },
    ];
    for (const { value, icon, color } of cases) {
        test(`should render ${value} as ${icon} with ${color}`, () => {
            // given
            const ctx = loadGlobalJs();
            // when
            const result = ctx.renderStanding(value, "display");
            // then
            assert.ok(result.includes(` ${icon} `), result);
            assert.ok(result.includes(`style="${color};`), result);
            assert.ok(result.includes(`title="${value}"`), result);
        });
    }

    for (const type of ["sort", "filter", "type"]) {
        test(`should return the plain value for ${type}`, () => {
            // given
            const ctx = loadGlobalJs();
            // when
            const result = ctx.renderStanding(-5, type);
            // then
            assert.equal(result, -5);
        });
    }
});

describe("rememberLastTab", () => {
    const KEY = "app-page-rememberLastTab";
    const createTabs = {
        links: () => [
            new FakeTab({ href: "#first" }),
            new FakeTab({ href: "#second" }),
        ],
        buttons: () => [
            new FakeTab({ target: "#first" }),
            new FakeTab({ target: "#second" }),
        ],
    };

    for (const [kind, create] of Object.entries(createTabs)) {
        test(`should store the last shown tab for ${kind}`, () => {
            // given
            const tabs = create();
            const localStorage = new FakeStorage();
            const ctx = loadGlobalJs({ tabs, localStorage });
            ctx.rememberLastTab("app", "page");
            // when
            tabs[1].show();
            // then
            assert.equal(localStorage.getItem(KEY), "#second");
        });

        test(`should show the stored tab for ${kind}`, () => {
            // given
            const tabs = create();
            const localStorage = new FakeStorage({ [KEY]: "#second" });
            const ctx = loadGlobalJs({ tabs, localStorage });
            // when
            ctx.rememberLastTab("app", "page");
            // then
            assert.deepEqual(
                tabs.map((tab) => tab.isShown),
                [false, true]
            );
        });
    }

    const keepCases = [
        { name: "no tab is stored", items: {} },
        { name: "the stored tab does not exist", items: { [KEY]: "#other" } },
        {
            name: "only another page has a stored tab",
            items: { "app-other-rememberLastTab": "#second" },
        },
    ];
    for (const { name, items } of keepCases) {
        test(`should keep the default tab when ${name}`, () => {
            // given
            const tabs = createTabs.links();
            const localStorage = new FakeStorage(items);
            const ctx = loadGlobalJs({ tabs, localStorage });
            // when
            ctx.rememberLastTab("app", "page");
            // then
            assert.ok(tabs.every((tab) => !tab.isShown));
        });
    }
});

describe("enableCopyToClipboard", () => {
    const cases = [
        {
            name: "copy the text of the clicked element once",
            element: { dataset: { text: "Bruce Wayne" } },
            want: ["Bruce Wayne"],
        },
        { name: "ignore clicks on other elements", element: null, want: [] },
    ];
    for (const { name, element, want } of cases) {
        test(`should ${name}`, () => {
            // given
            const clickListeners = [];
            const copied = [];
            const ctx = loadGlobalJs({ clickListeners, copied });
            ctx.enableCopyToClipboard();
            const target = {
                closest: (selector) =>
                    selector === ".copy_to_clipboard" ? element : null,
            };
            // when
            for (const listener of clickListeners) listener({ target });
            // then
            assert.deepEqual(copied, want);
        });
    }
});
