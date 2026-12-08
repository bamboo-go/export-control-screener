import { describe, expect, it } from "vitest";
import { buildPrompt, parseAnswer } from "./ai";
import { stableStringify, valuesHash } from "./hash";
import { buildTargets, isFresh, newDoc, normalizedValues } from "./state";
import type { DossierDoc, SectionDef } from "./types";

// バックエンド（tests/test_dossier.py）と同じテストベクタ
const HASH_VECTOR = { b: '日本語 & "quote"', a: [{ _id: "r1", name: "Alpha" }], c: { y: "", x: "非該当" } };
const HASH_EXPECTED = "a5417a398e8dbeceb7bbfd41455ac18a04541a4e482132f027603875d5b908bc";

const BASIC: SectionDef = {
  id: "basic",
  title: "基本情報",
  source: "ai",
  lead: "",
  ai_instruction: "正式名称など",
  fields: [
    { id: "official_name", label: "正式名称", type: "text", required: true },
    { id: "english_name", label: "英語表記", type: "text" },
    { id: "aliases", label: "別名・旧称", type: "text" },
    { id: "country", label: "国", type: "text" },
    { id: "head_office", label: "本社所在地", type: "text" },
  ],
};

const OWNERSHIP: SectionDef = {
  id: "ownership",
  title: "資本・支配関係",
  source: "ai",
  lead: "",
  ai_instruction: "親会社など",
  fields: [
    {
      id: "owners",
      label: "親会社・主要株主",
      type: "table",
      columns: [
        { id: "name", label: "名称" },
        { id: "country", label: "国" },
        { id: "share", label: "持株比率" },
        { id: "relation", label: "関係" },
      ],
    },
    { id: "state_owned", label: "国有企業・政府出資", type: "text" },
  ],
};

function doc(): DossierDoc {
  const d = newDoc("alice");
  d.received = { name: "Exampel Dynamics", country: "CN", address: "" };
  return d;
}

describe("hash", () => {
  it("matches the backend's canonical JSON + SHA-256", async () => {
    expect(stableStringify({ b: 1, a: [2, { d: null, c: "x" }] })).toBe('{"a":[2,{"c":"x","d":null}],"b":1}');
    expect(await valuesHash(HASH_VECTOR)).toBe(HASH_EXPECTED);
  });
});

describe("parseAnswer (JSON)", () => {
  it("reads a fenced JSON block with smart quotes, trailing commas, nulls and numbers", () => {
    const p = parseAnswer(
      BASIC,
      "調べた結果は以下のとおりです。\n```json\n{\n  “正式名称”: \"示例动力有限公司\",\n  \"英語表記\": \"Example Dynamics Co., Ltd.\",\n  \"別名・旧称\": [\"ExDyn\", \"旧 Example Tech\"],\n  \"国\": null,\n  \"本社所在地\": \"不明\",\n  \"設立年\": 2015,\n  \"出典\": [\"https://example.com/a\", \"https://example.com/b\"],\n}\n```",
    );
    expect(p.candidates).toBeUndefined();
    expect(p.values).toEqual({
      official_name: "示例动力有限公司",
      english_name: "Example Dynamics Co., Ltd.",
      aliases: "ExDyn; 旧 Example Tech",
      country: "",
      head_office: "",
    });
    expect(p.sources).toBe("https://example.com/a ; https://example.com/b");
  });

  it("returns candidates when several companies are listed", () => {
    const p = parseAnswer(BASIC, `{"候補": [{"正式名称": "Alpha Co", "国": "CN"}, {"正式名称": "Alpha Trading", "国": "HK"}]}`);
    expect(p.candidates?.map((c) => c.values.official_name)).toEqual(["Alpha Co", "Alpha Trading"]);
  });

  it("reads table rows from JSON objects", () => {
    const p = parseAnswer(
      OWNERSHIP,
      `{"親会社・主要株主": [{"名称": "Alpha Holdings", "国": "CN", "持株比率": "60%", "関係": "親会社"}, {"名称": "", "国": ""}], "国有企業・政府出資": "なし"}`,
    );
    const rows = p.values.owners as Record<string, string>[];
    expect(rows.map(({ _id, ...r }) => r)).toEqual([{ name: "Alpha Holdings", country: "CN", share: "60%", relation: "親会社" }]);
    expect(p.values.state_owned).toBe("");
  });
});

describe("parseAnswer (labelled lines)", () => {
  it("splits on labels even when the line breaks were lost when copying", () => {
    const p = parseAnswer(
      BASIC,
      "正式名称: 示例动力有限公司英語表記: Example Dynamics Co., Ltd.別名・旧称: ExDyn国: China本社所在地: 深圳市南山区（サンプル）   出典: https://example.com/a ; https://example.com/b",
    );
    expect(p.values).toEqual({
      official_name: "示例动力有限公司",
      english_name: "Example Dynamics Co., Ltd.",
      aliases: "ExDyn",
      country: "China",
      head_office: "深圳市南山区（サンプル）",
    });
    expect(p.sources).toBe("https://example.com/a ; https://example.com/b");
  });

  it("reads bold labels on separate lines and pipe table rows", () => {
    const p = parseAnswer(
      OWNERSHIP,
      "**国有企業・政府出資**：なし\n名称 | 国 | 持株比率 | 関係\n| **Alpha Holdings** | CN | 60% | 親会社 |\n|---|---|---|---|\n- Beta Capital ｜ HK ｜ 不明 ｜ 主要株主",
    );
    const rows = p.values.owners as Record<string, string>[];
    expect(rows.map(({ _id, ...r }) => (expect(_id).toBeTruthy(), r))).toEqual([
      { name: "Alpha Holdings", country: "CN", share: "60%", relation: "親会社" },
      { name: "Beta Capital", country: "HK", share: "", relation: "主要株主" },
    ]);
    expect(p.values.state_owned).toBe("");
  });
});

describe("buildPrompt", () => {
  it("uses the received name for basic info and the official name afterwards, and asks for JSON", () => {
    const d = doc();
    const p1 = buildPrompt(BASIC, d);
    expect(p1).toContain("受け取った社名: Exampel Dynamics");
    expect(p1).toContain('{"候補"');
    const tmpl = JSON.parse(p1.split("```json")[1].split("```")[0]);
    expect(Object.keys(tmpl)).toEqual(["正式名称", "英語表記", "別名・旧称", "国", "本社所在地", "出典"]);
    d.sections.basic = { values: { official_name: "示例动力有限公司", english_name: "Example Dynamics" }, sources: "", verification: null };
    const p2 = buildPrompt(OWNERSHIP, d);
    expect(p2).toContain("企業: 示例动力有限公司（Example Dynamics）");
    expect(p2).toContain('"親会社・主要株主": [');
    expect(p2).not.toContain("候補");
  });
});

describe("targets", () => {
  it("builds company, owners and officers, and detects stale results", () => {
    const d = doc();
    d.sections.basic = { values: { official_name: "示例动力有限公司", english_name: "Example Dynamics", aliases: "ExDyn" }, sources: "", verification: null };
    d.sections.ownership = { values: { owners: [{ _id: "o1", name: "Alpha", country: "CN", relation: "親会社" }, { _id: "o2", name: " " }] }, sources: "", verification: null };
    d.sections.officers = { values: { people: [{ _id: "p1", name: "Ivan Sampleov", title: "CEO", nationality: "RU" }] }, sources: "", verification: null };
    const t = buildTargets(d);
    expect(t.map((x) => [x.id, x.kind, x.name, x.aliases, x.country])).toEqual([
      ["company", "取引先", "示例动力有限公司", ["Example Dynamics", "ExDyn", "Exampel Dynamics"], "CN"],
      ["owner:o1", "親会社", "Alpha", [], "CN"],
      ["officer:p1", "役員（CEO）", "Ivan Sampleov", [], "RU"],
    ]);
    const entry = { target_id: "owner:o1", kind: "親会社", name: "Alpha", aliases: [], country: "CN" } as never;
    expect(isFresh(t[1], entry)).toBe(true);
    expect(isFresh({ ...t[1], country: "HK" }, entry)).toBe(false);
  });

  it("normalizes values the same way the server does before hashing", () => {
    const v = normalizedValues(OWNERSHIP, {
      values: { owners: [{ _id: "a", name: " Alpha ", country: "" }, { _id: "b", name: "" }] },
      sources: "",
      verification: null,
    });
    expect(v).toEqual({ owners: [{ _id: "a", name: "Alpha", country: "", share: "", relation: "" }], state_owned: "" });
  });
});
