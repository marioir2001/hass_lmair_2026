## Unreleased — stability follow-up

- Allow 3 seconds for control responses while keeping polling at 1 second; never replay a control POST after a read timeout. Add regression tests and document the uncertainty of delivery.

- Serialize connector requests, prioritize queued commands over polling, preserve command order and reject control POST redirects; keep timeout conversion and safe retry behavior.
- Reuse recent marker poll results in periodic health checks, avoid duplicate startup reads, and back off failing feature polls with bounded recovery delays.
- Start periodic polling after successful setup; discard late results and drain polling requests on unload.
- Validate HTTP status codes and JSON shapes; tolerate malformed weather fields, mixed radio line endings and empty codes, and preserve explicit endpoint ports/schemes.
- Extend feature diagnostics, avoid logging command payloads and HTTP response bodies, and guard legacy hardware tests behind explicit opt-in.
- Check a second configuration response before automatic registry cleanup and preserve entries when live marker or weather samples are missing; preserve shared devices.
- Add offline regression tests for cleanup, transport and recovery. No release or Home Assistant deployment is included.

## 1.4.0-beta.4

#### Added
- Recognize incoming `fske` radio signals in the existing radio signal reception workflow.

## 1.4.0-beta.2

#### Fixed
- Covers with identical actuator names in different zones are kept distinct by zone + actuator identity.
- Added an explicit zone + actuator suggested object ID for native covers.
- Cover timing lookup can now use stable `zone_name` + `actuator_name` selectors instead of depending only on Home Assistant entity IDs.
- Cover travel times keep decimal precision (for example 18.5 or 12.7 seconds).

#### Changed
- Marker switches are no longer categorized as diagnostic entities; they remain normal switch entities on the Marker device.
- Existing `entity_id` based `cover_timings` configuration remains supported for backwards compatibility.

## 1.3.0-beta.3

#### Added
- Last Radio Signal sensor
- Signal history
- Repeat counter
- Signal counter
- Learn Radio Signal service
- Learn Radio Signal button
- Reload Fixtures service

#### Changed
- Marker entities moved into a dedicated device

## 1.3.0-beta.4

#### Added
- Radio Learning Mode
- light_manager_air_radio_signal_learned event
- Radio learning notification

#### Improved
- Radio event handling
- Event entity reliability

## 1.3.0-beta.5

#### Added
- YAML Automation Generator
- Button to generate automation YAML from the last learned radio signal

#### Improved
- Radio workflow for creating Home Assistant automations

## 1.3.0-beta.6

#### Added
- Smart Synchronization
- Automatic detection of newly created devices
- Automatic detection of newly created zones
- Automatic detection of new scenes

#### Improved
- Reload service now performs a complete synchronization

## 1.3.0-beta.7

#### Added
- Automatic cleanup of removed devices
- Automatic cleanup of removed scenes
- Automatic cleanup of removed zones

#### Improved
- Entity registry cleanup
- Stable entity IDs during synchronization

## 1.3.0-beta.8

#### Added
- Automatic entity type migration
  - Cover → Switch
  - Cover → Light
  - Switch → Cover
  - and other supported conversions

#### Improved
- Synchronization engine
- Registry cleanup performance

#### Fixed
- Entity type changes no longer require deleting and re-adding the integration

## 1.3.0-beta.9

#### Added
- Synchronize button
- Synchronization result notification
- Diagnostic sensors
  - IP Address
  - Connection Status
  - Zone Counter
  - Device Counter
  - Scene Counter
  - Marker Counter

#### Improved
- User experience during synchronization

## 1.3.0-beta.10

#### Added
- XML Export button
- light_manager_air.export_xml service
- Export current XML to Home Assistant
- Timestamped XML snapshots
- XML debugging support

#### Improved
- Diagnostics for synchronization troubleshooting

## 1.3.0-beta.11

#### Added
- Native Home Assistant localization support
- Translation keys for buttons
- Translation keys for diagnostic sensors
- German translations
- English translations

#### Improved
- Home Assistant native multilingual support
- Entity naming according to Home Assistant standards

#### Fixed
- Various bug fixes
