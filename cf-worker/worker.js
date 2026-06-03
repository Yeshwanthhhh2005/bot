export default {
  async fetch(request) {
    const url = new URL(request.url);
    url.hostname = "botgpt-test-tv76slqqya-el.a.run.app";
    return fetch(new Request(url, request));
  }
};
