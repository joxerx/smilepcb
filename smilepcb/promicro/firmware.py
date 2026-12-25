"""RP2040 QMK, decoder outputs sink the diode current from GPIO pullups."""
from pathlib import Path
import json
import re

MATRIX = r'''#include QMK_KEYBOARD_H
#include "wait.h"

static const pin_t sense[@SENSE_COUNT@] = { @SENSE@ };
static const pin_t addr[3] = { @ADDRESS@ };

void matrix_init_custom(void) {
    for (unsigned r=0; r<@SENSE_COUNT@; ++r) setPinInputHigh(sense[r]);
    for (unsigned b=0; b<3; ++b) {
        setPinOutput(addr[b]);
        writePinLow(addr[b]);
    }
}

bool matrix_scan_custom(matrix_row_t current_matrix[]) {
    matrix_row_t sample[MATRIX_ROWS] = {0};
    for (unsigned c=0; c<@DRIVE_COUNT@; ++c) {
        for (unsigned b=0; b<3; ++b) {
            writePin(addr[b], (c >> b) & 1);
        }
        wait_us(30);
        for (unsigned r=0; r<@SENSE_COUNT@; ++r)
            if (!readPin(sense[r])) sample[@ROW@] |= (matrix_row_t)1 << @COL@;
    }
    bool changed = false;
    for (unsigned r=0; r<MATRIX_ROWS; ++r) {
        if (sample[r] != current_matrix[r]) changed = true;
        current_matrix[r] = sample[r];
    }
    return changed;
}
'''


def write(project,cfg):
    dest = project/'qmk'
    (dest/'keymaps/default').mkdir(parents=True)
    keyboard = dict(cfg['qmk'])
    size = keyboard.pop('matrix_size')
    (dest/'keyboard.json').write_text(json.dumps(keyboard,indent=2)+'\n')
    codes = ', '.join(k['keycode'] for k in cfg['layout']['keys'])
    (dest/'keymaps/default/keymap.c').write_text('#include QMK_KEYBOARD_H\n'
        'const uint16_t PROGMEM keymaps[][MATRIX_ROWS][MATRIX_COLS] = {[0]=LAYOUT('+codes+')};\n')
    if 'matrix_pins' in keyboard:
        return
    gpio = cfg['layout']['gpio']
    sink_rows = keyboard['diode_direction'] == 'COL2ROW'
    sense, drive = ('cols','rows') if sink_rows else ('rows','cols')
    scanner = MATRIX
    for name,value in dict(SENSE=', '.join(gpio[sense]),ADDRESS=', '.join(gpio['address']),
                           SENSE_COUNT='MATRIX_'+sense.upper(),DRIVE_COUNT='MATRIX_'+drive.upper(),
                           ROW='c' if sink_rows else 'r',COL='r' if sink_rows else 'c').items():
        scanner = scanner.replace('@'+name+'@',value)
    (dest/'matrix.c').write_text(scanner)
    (dest/'rules.mk').write_text('CUSTOM_MATRIX = lite\nSRC += matrix.c rgb_power.c\n')
    (dest/'config.h').write_text('#pragma once\n#define WS2812_TRST_US 300\n'
        '#define MATRIX_ROWS {rows}\n#define MATRIX_COLS {cols}\n'.format(**size))
    src = (Path(__file__).parents[1]/'data/keyboard/rgb_power.c').read_text()
    mapping = {'B8':gpio['rgb_data'],'B9':gpio['rgb_enable'],'F1':gpio['rgb_output_enable']}
    (dest/'rgb_power.c').write_text(re.sub(r'\b(B8|B9|F1)\b',lambda m:mapping[m[1]],src))
