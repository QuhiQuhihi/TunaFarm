const artwork = {
  atlas:'M2 5l7-3 6 3 7-3v17l-7 3-6-3-7 3zM9 2v17M15 5v17',
  menu:'M3 6h18M3 12h18M3 18h18',
  refresh:'M20 10a8 8 0 1 0-2 7M20 4v6h-6',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
  star:'m12 2 3 6.4 7 1-5 5 1.2 7L12 18l-6.2 3.4 1.2-7-5-5 7-1Z',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
  candle:'M5 5v3m0 8v4M3 8h4v8H3zM12 2v3m0 8v5M10 5h4v8h-4zM19 7v4m0 7v4m-2-11h4v7h-4z',
  line:'M3 3v18h18M6 15l5-6 4 3 6-8',
  table:'M3 4h18v16H3zM3 10h18M3 15h18M10 10v10',
  compare:'M3 8h17l-4-4m5 12H4l4 4',
  book:'M12 6c-3-2-6-2-10-2v15c4 0 7 0 10 2 3-2 6-2 10-2V4c-4 0-7 0-10 2Zm0 0v15',
  file:'M14 2H5a1 1 0 0 0-1 1v18a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V8l-6-6Zm0 0v6h6M8 12h8m-8 4h6',
  flask:'M8 3h8m-6 0v7l-6 9a1.4 1.4 0 0 0 1.3 2h13.4a1.4 1.4 0 0 0 1.3-2l-6-9V3M8 14h8',
  idea:'M9 18c0-4-4-4-4-9a7 7 0 1 1 14 0c0 5-4 5-4 9H9Zm1 3h4',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5',
  moon:'M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z',
  calendar:'M4 5h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM3 10h18M8 3v4m8-4v4',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 11v6m0-10v.4',
  right:'m9 6 6 6-6 6', down:'m6 9 6 6 6-6', close:'M5 5l14 14M5 19 19 5',
  expand:'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',
  external:'M7 17 19 5M7 5h12v12', plus:'M12 4v16M4 12h16',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9.4 9a2.7 2.7 0 1 1 4 2.3C12 12 12 13 12 14m0 3v.1',
};
function icon(name,size=20){
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${artwork[name]}"/></svg>`;
}
