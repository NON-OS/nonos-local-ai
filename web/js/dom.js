// DOM helpers and the page state every panel shares.
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];
export const state = {
  models: {},
  current: null,
  chat: [],
  chatId: null,
  chats: [],
  busy: false,
  job: null,
  lastJob: null,
};
