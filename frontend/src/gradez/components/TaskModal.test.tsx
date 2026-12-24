// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { TodoItem } from "../types";
import { TaskModal } from "./TaskModal";

afterEach(cleanup);

const ITEM: TodoItem = {
  suggestion: null,
  late_credit: null,
  late_exception: null,
  asked_kinds: [],
  id: "w1",
  title: "Volcano lab",
  item_type: "assignment",
  course_name: "F Block: Chemistry 1A 2026-27 331-10",
  course_key: "331-10",
  due_raw: "Jan 4, 8:30 AM",
  due_date: "2027-01-04",
  category: "due",
  done: false,
  done_source: null,
  marked_by: null,
  classroom_status: null,
  grade: null,
  points_possible: 100,
  instructions: "Read pages 1 to 4.\nAnswer every question.",
  materials: ["PDF: Lab sheet", "Google Docs: Lab report"],
  teacher_name: null,
  teacher_emails: [],
  link: "/c/abc",
};

const show = (item: TodoItem) =>
  render(
    <TaskModal
      item={item}
      suggestion={null}
      helpKinds={[]}
      onSuggest={() => {}}
      onAskTeacher={async () => null}
      onSetException={async () => true}
      onClose={() => {}}
      onToggle={() => {}}
      courseNames={{}}
    />,
  );

it("shows what the teacher wrote and what is attached", () => {
  show(ITEM);
  expect(screen.getByText("Chemistry 1A")).toBeTruthy();
  expect(screen.getByText(/Read pages 1 to 4\./).textContent).toBe(ITEM.instructions);
  expect(screen.getByText("PDF: Lab sheet")).toBeTruthy();
  expect(screen.getByText("Google Docs: Lab report")).toBeTruthy();
  expect(screen.getByText("Open in Classroom")).toBeTruthy();
});

it("leaves the instructions out when the API didn't send any", () => {
  show({ ...ITEM, instructions: undefined, materials: undefined });
  expect(screen.queryByText("Instructions")).toBeNull();
  expect(screen.getByText("Open in Classroom")).toBeTruthy();
});
