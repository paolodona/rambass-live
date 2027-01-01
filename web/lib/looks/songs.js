// One look per song. This is the file to edit when a look is not right: the scene behind, the
// five colours [back, second, accent, ink, edge], the letters, how a line arrives, and which
// words set something off.
import { rect, label, at } from './draw.js';

const look = (scene, font, entrance, palette, about, more = {}) => ({ scene, font, entrance, palette: palette.split(' '), about, size: 1, ...more });

// Mother Sacher sings broken English and then translates it: say which one is up.
function language(g, { song, line, i }) {
  if (/traduciamo|mother sacher|bestest cake/i.test(line.text)) return;
  const last = song.lines.slice(0, i + 1).reverse().find((l) => /traduciamo|mother sacher|bestest|in one time|my mother|my father|perfect english|the sacher/i.test(l.text));
  const italian = !!last && /traduciamo/i.test(last.text);
  at(g, 170, 175, () => {
    (italian ? ['#008c45', '#f4f5f0', '#cd212a'] : ['#012169', '#c8102e', '#012169']).forEach((f, k) => rect(g, -111 + k * 74, -34, 74, 68, f));
    label(g, italian ? 'ITALIANO' : 'ENGLISH', 2, 5, 42, 'bangers', '#000'); label(g, italian ? 'ITALIANO' : 'ENGLISH', 0, 2, 42, 'bangers', '#fff');
  }, { rot: -0.12 });
}

export const LOOKS = {
  'covers/the-final-countdown': look('launch', 'bungee', 'rise', '#03001e #3a0ca3 #f72585 #ffffff #10002b', 'Blast-off: rushing stars and a rocket that climbs through the song.', { size: 0.85, on: [[/countdown/i, 'flash']] }),
  'covers/18-and-life': look('street', 'anton', 'fade', '#0b0c10 #1f2833 #c9a227 #f1f1f1 #050505', 'A small town at night behind bars, with a police light going round.'),
  'covers/i-want-it-all': look('stadium', 'anton', 'slam', '#0d1b4c #5a189a #ffd60a #ffffff #10002b', 'A stadium: floodlights and a crowd with its arms up.', { on: [[/want it all/i, 'flash']] }),
  'covers/john-holmes': look('disco', 'shrikhand', 'spin', '#2d004f #8a0868 #ff5cd6 #fff0fb #240046', 'Seventies neon: mirror ball, lit floor, and a very large moustache.', { size: 0.9 }),
  'covers/danneggia-l-erezione': look('funk', 'righteous', 'wave', '#101820 #00b4a6 #ff4d00 #fff8e7 #051014', 'Funk: a screen-wide equaliser.'),

  'diversamente-giovani/intro': look('sunrise', 'righteous', 'fade', '#1b1f5e #ff7b54 #ffd56b #ffffff #3b1c32', 'Walk-on music: the sun coming up.'),
  'diversamente-giovani/formaygrana': look('sunburst', 'luckiestguy', 'slide', '#08a6a1 #12bdb2 #ff8a00 #ffffff #1a1030', 'Sunny cartoon; the chorus turns pink.', { chorus: /non pensar|tanto buoni|svegli|maroni|ramba|simpaticoni/i, chorusPalette: '#ff3d81 #ff6a9e #ffd400 #ffffff #1a1030'.split(' '), plate: '#123b5dcc', on: [[/RAMBAA/, 'confetti'], [/a-u+h/i, 'notes']] }),
  'diversamente-giovani/mother-sacher': look('bakery', 'bangers', 'drop', '#2a0f0a #6b2b17 #d62f4b #ffd400 #120402', 'Metal bakery: dripping chocolate, cake, and a tag for ENGLISH or ITALIANO.', { size: 1.1, named: [/mother sacher|bestest cake/i, 'metalmania'], on: [[/cake|sacher/i, 'confetti'], [/urgh|ughh/i, 'shake']], tag: language }),
  'diversamente-giovani/bambolina': look('dollshop', 'pacifico', 'pop', '#f9d5e5 #f4bcd3 #d6336c #fffafc #6a1b4d', 'A porcelain-doll shop: striped paper, shelves of hearts, one cracked.', { size: 0.85, on: [[/bambolina|cuore/i, 'hearts']] }),
  'diversamente-giovani/itturfiatrugoy': look('teleshop', 'bangers', 'spin', '#0077b6 #00b4d8 #ffd60a #ffffff #03045e', 'A teleshopping channel, price stickers and a brown airship going by.', { on: [[/itturfiatrugoy/i, 'confetti'], [/ascolti|signore/i, 'flash']] }),
  'diversamente-giovani/il-phurgone': look('vanroad', 'shrikhand', 'twist', '#2b1148 #6d1b7b #ffd23f #fff4d6 #3a0d4d', 'Seventies dance hall with the van on the road; "brum" rattles the screen.', { size: 0.9, on: [[/brum|pistoni|vibrazioni/i, 'shake'], [/luna|maramao/i, 'moon']] }),
  'diversamente-giovani/orologiaio': look('gears', 'metalmania', 'jitter', '#060203 #3b0a0d #b00000 #e8e2da #000000', 'Death metal: black and blood, gears jumping a tooth at a time.', { size: 1.25, on: [[/aius|orologia/i, 'flash']] }),
  'diversamente-giovani/il-cellulare': look('phone', 'pressstart2p', 'type', '#9bbc0f #306230 #8bac0f #e0f8d0 #0f380f', 'An old mobile screen: pixel letters and texts floating up.', { size: 0.55, plate: '#0f380fcc' }),
  'diversamente-giovani/per-niente-stanca': look('winter', 'lilitaone', 'rise', '#1d3557 #a8dadc #ff6b9d #ffffff #14213d', 'Winter snow that turns to petals on the chorus.', { chorus: /per niente stanca/i, chorusPalette: '#5a189a #ff99c8 #ffd6e8 #ffffff #240046'.split(' ') }),
  'diversamente-giovani/superman': look('comic', 'bangers', 'pop', '#1e90ff #63b3ff #ef233c #fff200 #101030', 'Comic book sky: printed dots, clouds, an aeroplane.', { size: 1.05, on: [[/volerei|superman/i, 'flash']] }),
  'diversamente-giovani/se-sei-felice': look('party', 'luckiestguy', 'pop', '#ffbe0b #fb5607 #3a86ff #ffffff #2b1a00', 'A children’s party, clapping in time.', { on: [[/felice/i, 'confetti']] }),
  'diversamente-giovani/mandami-un-faxe': look('fax', 'specialelite', 'type', '#23343b #f3efe2 #6dff8a #1c1c1c #f3efe2', 'A fax creeping out of the machine, the words typed onto it.', { size: 0.8, width: 880, plate: '#00000000' }),
  'diversamente-giovani/la-ragazza-da-milano': look('milano', 'righteous', 'rise', '#10163a #4b2c6f #1f2447 #fff6e0 #0b0d21', 'Milan at night: spires, windows, a tram.', { on: [[/da milano/i, 'hearts'], [/pensavate|pensar male/i, 'flash']] }),
  'diversamente-giovani/diversamente-giovani': look('festival', 'rye', 'fade', '#250815 #5c1a2e #a4161a #ffe9b0 #250815', 'A song festival for the elderly: curtains, footlights, flowers.', { size: 0.85, on: [[/scorregg/i, 'bubbles'], [/birra/i, 'bubbles']] }),
  'diversamente-giovani/outro': look('starfield', 'pacifico', 'fade', '#020111 #20124d #ff758f #ffffff #020111', 'Closing credits among the stars.'),

  'tutti-in-fila/intro-portamistica-z-z-i': look('radio', 'rye', 'fade', '#12002b #3c096c #ff3b30 #ffd60a #12002b', 'A late-night radio show: on air, the dial moving, levels jumping.', { size: 0.65 }),
  'tutti-in-fila/i-puffi': look('mushrooms', 'luckiestguy', 'pop', '#023e8a #48cae4 #e63946 #ffffff #03045e', 'A blue mushroom village under the moon.', { chorus: /grande puffo|dittatore|rivoluzione|rivolta/i, chorusPalette: '#3c0008 #c1121f #ffd60a #ffffff #250000'.split(' '), on: [[/rivoluzione|rivolta/i, 'flash'], [/dittatore|impostore/i, 'shake']] }),
  'tutti-in-fila/tutti-in-fila': look('queue', 'anton', 'slide', '#f4c20d #e8b400 #e63946 #ffffff #111111', 'Everybody queueing, shuffling forward on the beat.', { size: 1.15, plate: '#111111aa', on: [[/tutti (in fila|dritti)/i, 'flash']] }),
  'tutti-in-fila/ampiamente-contestabile': look('protest', 'permanentmarker', 'slam', '#ff595e #ffca3a #1982c4 #ffffff #1a1a1a', 'A protest march with unhelpful placards.', { on: [[/cazzo|coglione|casino/i, 'shake'], [/ampiamente contestabile/i, 'flash'], [/certe notti|raggio di sole/i, 'notes']] }),
  'tutti-in-fila/intro-vibratore': look('hum', 'righteous', 'wave', '#0b0033 #370665 #35d0ba #ffffff #0b0033', 'A low hum drawn as rings.'),
  'tutti-in-fila/la-vera-storia-del-vibratore': look('archive', 'specialelite', 'type', '#e9dcc0 #6f4e37 #a4161a #2b1d0e #f5ead0', 'A solemn old documentary: paper, frame, projector flicker.', { plate: '#00000000', on: [[/contatto/i, 'flash'], [/this is the music/i, 'notes']] }),
  'tutti-in-fila/la-canzone-del-tonno': look('sea', 'lilitaone', 'wave', '#0096c7 #03045e #ffb703 #ffffff #023047', 'Under the sea with the tuna.', { on: [[/tonno/i, 'bubbles']] }),
  'tutti-in-fila/skizzo-sonovabic': look('jazz', 'anton', 'twist', '#f1e3c6 #e4572e #17a398 #ffffff #1b1b1e', 'A jazz record sleeve that rearranges itself each bar.'),
  'tutti-in-fila/manlio': look('karaoke', 'shrikhand', 'spin', '#1a0000 #4a0418 #ffd700 #fff3c4 #2b0000', 'A karaoke bar devoted to one man: bulbs, spotlights and IO everywhere.', { size: 0.85, on: [[/karaoke|grazie/i, 'notes'], [/stronz|culo|cagare/i, 'shake']] }),
  'tutti-in-fila/la-canzone-del-solero': look('beach', 'pacifico', 'wave', '#48bfe3 #ffd166 #ff5d8f #ffffff #7a2e0e', 'A hot beach and dancing ice lollies.', { size: 0.9, on: [[/solero/i, 'confetti']] }),
  'tutti-in-fila/l-esercito-del-surf': look('surf', 'lilitaone', 'wave', '#ff9e00 #ff4d6d #ffd23f #ffffff #3d0c02', 'Sixties surf: striped sunset, waves and boards.', { on: [[/esercito/i, 'bubbles'], [/banconota/i, 'flash']] }),
};

/** `album/slug`, whatever number the song has in its folder name. */
export const keyOf = (ref) => ref.replace(/\/\d+-/, '/');

const PLAIN = look('starfield', 'anton', 'pop', '#05050f #151535 #ff4d6d #ffffff #000000', 'Not designed yet.');
export const lookFor = (ref) => LOOKS[keyOf(ref)] || PLAIN;
