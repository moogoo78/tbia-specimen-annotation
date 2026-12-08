#!/usr/bin/env node
/**
 * Courses, driven in the real page: an admin (who may always teach) creates a
 * course, a student joins it through /join/:code, the teacher assigns from
 * Explore, and the assigned record shows its lock — the student's form stays
 * open, everyone else's is replaced by the notice. Ends by archiving the
 * course, which releases every lock it took.
 *
 * It **changes data** (a course, a membership, assignments; no annotations),
 * so it runs only with COURSE_WRITE=1. Point it at a throwaway annotations
 * store, never the one you back up. The course it creates is titled MARKER and
 * left archived.
 *
 *   COURSE_WRITE=1 node frontend/tests/courses.mjs   # needs `make api` + `make web`
 *
 * TEACHER / STUDENT / STRANGER are dev-login emails; override them for a store
 * seeded before the demo users were renamed.
 */
import {
  Page, check, launchChrome, report, requireServer, sleep, test,
} from "./cdp.mjs";

export const MARKER = "cdp-courses-test";
const TEACHER = process.env.TEACHER || "admin@tbia.test";
const STUDENT = process.env.STUDENT || "contributor@tbia.test";
const STRANGER = process.env.STRANGER || "curator@tbia.test";
// Any filter with records works; the store's first dataset is looked up below.

class CoursePage extends Page {
  text() { return this.eval("document.body.textContent"); }
  api(path, init) {
    return this.eval(`fetch(${JSON.stringify("/api" + path)}, Object.assign({ headers: {
      "Content-Type": "application/json", Authorization: "Bearer " + localStorage.getItem("tbia_token") } },
      ${JSON.stringify(init || {})})).then((r) => r.json())`);
  }
  async devLogin(email) {
    return this.eval(`(async () => {
      const r = await fetch("/api/auth/dev-login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: ${JSON.stringify(email)} }),
      });
      if (!r.ok) return null;
      localStorage.setItem("tbia_token", (await r.json()).access_token);
      return "ok";
    })()`);
  }
  async button(text) {
    await this.eval(`(() => {
      const b = [...document.querySelectorAll("button")].find((el) => el.innerText.trim() === ${JSON.stringify(text)});
      if (!b) throw new Error("no button " + ${JSON.stringify(text)});
      b.click();
    })()`);
    await sleep(700);
  }
  /** Set an input the way typing does: React sees a value only through its own setter. */
  async type(selector, value) {
    await this.eval(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) throw new Error("no " + ${JSON.stringify(selector)});
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, ${JSON.stringify(value)});
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    })()`);
    await sleep(500);
  }
}

async function main() {
  await requireServer("courses");
  if (process.env.COURSE_WRITE !== "1") {
    console.log("courses: changes data — set COURSE_WRITE=1 against a throwaway store to run");
    return;
  }
  const stopChrome = await launchChrome();
  const page = await CoursePage.open("about:blank");
  let courseId = null;
  let code = null;
  let occ = null;
  try {
    await page.goto("/");
    if (!(await page.devLogin(TEACHER))) throw new Error("dev login is off (NDB_DEV_MODE + NDB_DEV_LOGIN)");

    await test("teacher creates a course on /courses", async () => {
      await page.goto("/courses");
      await page.type('input[placeholder^="Course title"], input[placeholder^="課程名稱"]', MARKER);
      const create = (await page.text()).includes("建立") ? "建立" : "Create";
      await page.button(create);
      await page.settle(1200);
      const url = await page.url();
      courseId = Number(url.split("/courses/")[1]);
      check("lands on the new course", Number.isFinite(courseId) && courseId > 0, url);
      code = await page.eval(`document.querySelector("[data-invite-code]")?.textContent`);
      check("shows an invite code", !!code && code.length === 8, code);
    });

    await test("student joins through /join/:code", async () => {
      await page.devLogin(STUDENT);
      await page.goto(`/join/${code}`);
      const text = await page.text();
      check("says the teacher will see their name", /teacher will see|教師可以看到/.test(text));
      const join = text.includes("加入這個課程") ? "加入這個課程" : "Join this course";
      await page.button(join);
      await page.settle(1000);
      check("lands on the course", (await page.url()) === `/courses/${courseId}`, await page.url());
    });

    await test("teacher sets a goal and assigns from Explore", async () => {
      await page.devLogin(TEACHER);
      await page.goto(`/courses/${courseId}`);
      const sid = (await page.api(`/courses/${courseId}`)).members?.[0]?.user_id;
      await page.type(`[data-goal="${sid}"]`, "1");
      await page.settle(800);
      const goal = (await page.api(`/courses/${courseId}`)).members?.[0]?.goal;
      check("goal saved on blur", goal === 1, `goal ${goal}`);

      const ds = (await page.api("/datasets?limit=1"))?.[0]?.tbia_dataset_id
        ?? (await page.api("/datasets?limit=1"))?.items?.[0]?.tbia_dataset_id;
      await page.goto(`/explore${ds ? `?source=x/${encodeURIComponent(ds)}` : ""}`);
      await page.settle(1500);
      await page.eval(`document.querySelector("[data-assign-course]").click()`);
      await page.settle(1200);
      await page.eval(`(() => {
        const sel = [...document.querySelectorAll("select")].find((s) => [...s.options].some((o) => o.text.startsWith(${JSON.stringify(MARKER)})));
        if (!sel) throw new Error("course not offered");
        const opt = [...sel.options].find((o) => o.text.startsWith(${JSON.stringify(MARKER)}));
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, opt.value);
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      })()`);
      await sleep(300);
      const go = (await page.text()).includes("分派給課程") ? "分派" : "Assign";
      await page.button(go);
      await page.settle(1500);
      const result = await page.eval(`document.querySelector("[data-assign-result]")?.textContent`);
      check("reports one assigned", /\b1\b/.test(result || ""), result);
      const tasks = (await page.api(`/courses/${courseId}`)).tasks ?? [];
      occ = tasks[0]?.occurrence_id;
      check("one open task", tasks.length === 1 && tasks[0].state === "open", JSON.stringify(tasks.map((x) => x.state)));
    });

    await test("the record shows its lock, and only the student keeps the form", async () => {
      await page.devLogin(STRANGER);
      await page.goto(`/record/${encodeURIComponent(occ)}`);
      await page.settle(1500);
      check("banner for a stranger", !!(await page.eval(`!!document.querySelector("[data-record-lock]")`)));
      const t1 = await page.text();
      check("stranger's form replaced by the notice", /reserved for a course assignment|保留給課程分派/.test(t1));
      const lock = await page.eval(`fetch("/api/occurrences/${encodeURIComponent(occ)}/lock").then((r) => r.json())`);
      check("lock names nobody", Object.keys(lock).sort().join() === "can_write,locked,until", JSON.stringify(lock));

      await page.devLogin(STUDENT);
      await page.goto(`/record/${encodeURIComponent(occ)}`);
      await page.settle(1500);
      const t2 = await page.text();
      check("student sees the banner", !!(await page.eval(`!!document.querySelector("[data-record-lock]")`)));
      check("student keeps the form", !/reserved for a course assignment|保留給課程分派/.test(t2));
    });

    await test("the student's assignment is on /me", async () => {
      await page.goto("/me");
      await page.settle(1200);
      check("task row on /me", !!(await page.eval(`!!document.querySelector("[data-task]")`)));
    });
  } finally {
    if (courseId) {
      await page.devLogin(TEACHER);
      await page.api(`/courses/${courseId}`, { method: "PATCH", body: JSON.stringify({ archived: true }) });
      if (occ) {
        const lock = await page.eval(`fetch("/api/occurrences/${encodeURIComponent(occ)}/lock").then((r) => r.json())`);
        check("archiving released the lock", lock.locked === false, JSON.stringify(lock));
      }
    }
    await page.close();
    stopChrome();
  }
  report();
}

main();
