import { describe, expect, it } from "vitest";
import { buildCompanyPrompt, buildOwnersPrompt } from "./guide";
import { parseCompanyAnswer, parseOwnersAnswer } from "./parse";
import { buildTargets, emptyState, newOwner, targetKey } from "./state";

describe("parseCompanyAnswer", () => {
  it("reads the summary block and treats 不明 as empty", () => {
    const text = `調査の結果、以下の企業が該当します。
正式名称: 本文中の言及
**正式名称**：Example Dynamics Co., Ltd.
英語表記: Example Dynamics Co., Ltd.
別名: ExDyn; 旧 Example Tech、深圳示例
国: 中国
住所: 不明
根拠URL: https://example.com/about`;
    expect(parseCompanyAnswer(text)).toEqual({
      officialName: "Example Dynamics Co., Ltd.",
      englishName: "Example Dynamics Co., Ltd.",
      aliases: "ExDyn; 旧 Example Tech; 深圳示例",
      country: "中国",
      address: "",
      sourceUrl: "https://example.com/about",
    });
  });

  it("returns nothing for free text", () => {
    expect(parseCompanyAnswer("該当する企業は見つかりませんでした。")).toEqual({});
  });
});

describe("parseOwnersAnswer", () => {
  it("reads pipe rows and markdown tables, skipping headers and separators", () => {
    const text = `名称 | 国 | 持株比率 | 関係
1. Alpha Holdings | CN | 60% | 親会社
| 名称 | 国 | 持株比率 | 関係 |
|---|---|---|---|
| **Beta Capital** | HK | 不明 | 主要株主 |
- Gamma Fund ｜ SG ｜ 8%`;
    expect(parseOwnersAnswer(text)).toEqual([
      { name: "Alpha Holdings", country: "CN", share: "60%", relation: "親会社" },
      { name: "Beta Capital", country: "HK", share: "", relation: "主要株主" },
      { name: "Gamma Fund", country: "SG", share: "8%", relation: "" },
    ]);
  });
});

describe("buildTargets", () => {
  it("uses the official name and passes other names as aliases", () => {
    const s = emptyState();
    s.received = { name: "Example Dyn", country: "CN", address: "" };
    s.company = { ...s.company, officialName: "示例动力有限公司", englishName: "Example Dynamics Co., Ltd.", aliases: "ExDyn; Example Dyn" };
    s.owners = [newOwner({ name: "Alpha Holdings", country: "CN", relation: "親会社" }), newOwner({ name: "  " })];
    const t = buildTargets(s);
    expect(t.map((x) => [x.kind, x.name, x.aliases, x.country])).toEqual([
      ["取引先", "示例动力有限公司", ["Example Dynamics Co., Ltd.", "ExDyn", "Example Dyn"], "CN"],
      ["親会社", "Alpha Holdings", [], "CN"],
    ]);
  });

  it("falls back to the received name and detects input changes", () => {
    const s = emptyState();
    s.received.name = "Foo";
    const [t] = buildTargets(s);
    expect(t.name).toBe("Foo");
    s.company.country = "JP";
    expect(targetKey(buildTargets(s)[0])).not.toBe(targetKey(t));
  });
});

describe("prompts", () => {
  it("embeds inputs and the fixed answer format", () => {
    const p1 = buildCompanyPrompt({ name: "Example Dyn", country: "CN", address: "" });
    expect(p1).toContain("受け取った社名: Example Dyn");
    expect(p1).toContain("住所: 不明");
    expect(p1).toMatch(/正式名称:\n英語表記:/);
    const s = emptyState();
    s.company.officialName = "示例动力有限公司";
    s.company.englishName = "Example Dynamics";
    const p2 = buildOwnersPrompt(s.company, s.received);
    expect(p2).toContain("企業: 示例动力有限公司（Example Dynamics）");
    expect(p2).toContain("名称 | 国 | 持株比率 | 関係");
  });
});
