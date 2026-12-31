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

/** Load global.js like a browser script. */
function loadGlobalJs() {
    const context = {};
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(GLOBAL_JS, "utf8"), context);
    return context;
}

describe("renderStanding", () => {
    const cases = [
        { value: -10, icon: "fa-minus-square", color: "color:#930404" },
        { value: -5.1, icon: "fa-minus-square", color: "color:#930404" },
        { value: -5, icon: "fa-minus-square", color: "color:#c34704" },
        { value: -0.1, icon: "fa-minus-square", color: "color:#c34704" },
        { value: 0, icon: "fa-equals", color: "background:#878787" },
        { value: 0.1, icon: "fa-plus-square", color: "color:#2a64c3" },
        { value: 5, icon: "fa-plus-square", color: "color:#2a64c3" },
        { value: 5.1, icon: "fa-plus-square", color: "color:#042177" },
        { value: 10, icon: "fa-plus-square", color: "color:#042177" },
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
    const cases = [
        { name: "app ID", args: [undefined, "page", "#tab"] },
        { name: "page ID", args: ["app", undefined, "#tab"] },
        { name: "default tab", args: ["app", "page", undefined] },
        { name: "tab ID", args: ["app", "page", "#tab", 1] },
    ];
    for (const { name, args } of cases) {
        test(`should reject invalid ${name}`, () => {
            // given
            const ctx = loadGlobalJs();
            // when / then
            assert.throws(() => ctx.rememberLastTab(...args), {
                name: "TypeError",
            });
        });
    }
});
