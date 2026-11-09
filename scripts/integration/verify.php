<?php
// Original MIT integration harness; Moodle itself remains an external GPL consumer.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->dirroot . '/course/lib.php');
require_once($CFG->libdir . '/questionlib.php');
require_once($CFG->dirroot . '/question/editlib.php');
require_once($CFG->dirroot . '/question/format.php');
require_once($CFG->dirroot . '/question/format/xml/format.php');
require_once($CFG->dirroot . '/question/engine/lib.php');

function check($condition, string $field): void {
    if (!$condition) {
        throw new RuntimeException('Falha na verificação: ' . $field);
    }
}

function near($actual, $expected, string $field): void {
    check(abs((float)$actual - (float)$expected) <= 0.000001, $field);
}

function plain(string $html): string {
    $html = preg_replace('~<p><img\b[^>]*></p>~i', '', $html);
    $html = preg_replace('~<br\s*/?>\n?~i', "\n", $html);
    $html = preg_replace('~</p>\s*<p>~i', "\n\n", $html);
    return html_entity_decode(strip_tags($html), ENT_QUOTES | ENT_HTML5, 'UTF-8');
}

function normal_text(string $text): string {
    return str_replace(["\r\n", "\r"], "\n", $text);
}

function new_course(string $suffix): object {
    global $DB;
    $category = $DB->get_record('course_categories', [], '*', MUST_EXIST);
    return create_course((object)[
        'fullname' => 'Synthetic questions ' . $suffix,
        'shortname' => 'synthetic-' . $suffix,
        'category' => $category->id,
    ]);
}

function importer(object $course, string $filename): qformat_xml {
    $context = context_course::instance($course->id);
    $format = new qformat_xml();
    $format->setCourse($course);
    $format->setContexts([$context]);
    $format->setCategory(question_make_default_categories([$context]));
    $format->setFilename($filename);
    $format->setRealfilename('questions.xml');
    $format->setCatfromfile(true);
    $format->setContextfromfile(false);
    $format->setMatchgrades('error');
    $format->setStoponerror(true);
    $format->set_display_progress(false);
    ob_start();
    $success = $format->importpreprocess() && $format->importprocess() && $format->importpostprocess();
    $messages = ob_get_clean();
    check($success && $format->importerrors === 0, 'Moodle qformat_xml::importprocess');
    check(count($format->questionids) > 0, 'imported question ids');
    return $format;
}

function snapshot(int $qid): array {
    global $DB;
    $q = question_bank::load_question_data($qid);
    $definition = question_bank::load_question($qid);
    $categoryid = $definition->category;
    $path = [];
    while ($categoryid) {
        $category = $DB->get_record('question_categories', ['id' => $categoryid], '*', MUST_EXIST);
        if ($category->parent) {
            array_unshift($path, $category->name);
        }
        $categoryid = $category->parent;
    }
    $contextid = $DB->get_field('question_categories', 'contextid', ['id' => $definition->category], MUST_EXIST);
    $tags = array_values(core_tag_tag::get_item_tags_array('core_question', 'question', $qid,
        core_tag_tag::BOTH_STANDARD_AND_NOT, 0, false));
    sort($tags);
    $files = [];
    foreach (get_file_storage()->get_area_files($contextid, 'question', 'questiontext', $qid, 'filename', false) as $file) {
        $files[] = ['filename' => $file->get_filename(), 'sha256' => hash('sha256', $file->get_content()),
                    'size' => (int)$file->get_filesize(), 'mimetype' => $file->get_mimetype()];
    }
    $answers = [];
    foreach ($q->options->answers as $answer) {
        $text = $answer->answer;
        if ($q->qtype === 'truefalse') {
            $text = ((int)$answer->id === (int)$q->options->trueanswer) ? 'true' : 'false';
        }
        $answers[] = ['text' => $text, 'fraction' => (float)$answer->fraction,
                      'feedback' => $answer->feedback, 'tolerance' => isset($answer->tolerance) ? (float)$answer->tolerance : null];
    }
    $options = [];
    if ($q->qtype === 'multichoice') {
        $options = ['single' => (bool)$q->options->single, 'shuffle' => (bool)$q->options->shuffleanswers,
                    'answernumbering' => $q->options->answernumbering,
                    'correctfeedback' => $q->options->correctfeedback,
                    'partiallycorrectfeedback' => $q->options->partiallycorrectfeedback,
                    'incorrectfeedback' => $q->options->incorrectfeedback];
    } elseif ($q->qtype === 'shortanswer') {
        $options = ['case_sensitive' => (bool)$q->options->usecase];
    } elseif ($q->qtype === 'numerical') {
        $options = ['unitgradingtype' => (int)$definition->unitgradingtype,
                    'showunits' => (int)$q->options->showunits,
                    'unitsleft' => (bool)$definition->unitsleft,
                    'unit_count' => count($q->options->units)];
    }
    return ['id' => $definition->idnumber, 'qtype' => $q->qtype, 'category' => $path,
            'name' => $q->name, 'questiontext' => $q->questiontext,
            'questiontextformat' => (int)$q->questiontextformat,
            'feedback' => $q->generalfeedback, 'points' => (float)$q->defaultmark,
            'penalty' => (float)$q->penalty, 'tags' => $tags, 'files' => $files,
            'answers' => $answers, 'options' => $options, 'definition_class' => get_class($definition)];
}

function verify_expected(array $actual, array $expected): void {
    $id = $expected['id'];
    $type = in_array($expected['type'], ['single_choice', 'multiple_choice']) ? 'multichoice' : $expected['type'];
    check($actual['id'] === $id && $actual['qtype'] === $type, "$id type/idnumber");
    check($actual['name'] === $expected['name'], "$id name");
    check($actual['category'] === $expected['category'], "$id category path");
    check(plain($actual['questiontext']) === normal_text($expected['text']), "$id question text");
    check($actual['questiontextformat'] === (int)FORMAT_HTML, "$id HTML format");
    check(plain($actual['feedback']) === normal_text($expected['feedback']), "$id feedback");
    near($actual['points'], $expected['points'], "$id points");
    near($actual['penalty'], $expected['penalty'], "$id penalty");
    $tags = $expected['tags'];
    sort($tags);
    check($actual['tags'] === $tags, "$id tags");
    check(count($actual['answers']) === count($expected['answers']), "$id answer count");
    // Moodle fixes true/false answer order independently of the XML input order.
    if ($type === 'truefalse') {
        usort($expected['answers'], fn($a, $b) => ($a['text'] === 'true') ? -1 : 1);
    }
    foreach ($expected['answers'] as $index => $answer) {
        $stored = $actual['answers'][$index];
        near($stored['fraction'], (float)$answer['fraction'] / 100, "$id fraction $index");
        check(plain($stored['feedback']) === normal_text($answer['feedback']), "$id answer feedback $index");
        if ($type === 'numerical') {
            near($stored['text'], $answer['value'], "$id value $index");
            near($stored['tolerance'], $answer['tolerance'], "$id tolerance $index");
        } else {
            $text = $type === 'multichoice' ? plain($stored['text']) : $stored['text'];
            check($text === normal_text($answer['text']), "$id answer text $index");
        }
    }
    if ($type === 'multichoice') {
        check($actual['options']['single'] === ($expected['type'] === 'single_choice'), "$id single");
        check($actual['options']['shuffle'] === $expected['shuffle'], "$id shuffle");
        check($actual['options']['answernumbering'] === 'abc', "$id answer numbering");
    } elseif ($type === 'shortanswer') {
        check($actual['options']['case_sensitive'] === $expected['case_sensitive'], "$id usecase");
    } elseif ($type === 'numerical') {
        check($actual['options']['unit_count'] === 0, "$id no units");
        check($actual['options']['unitgradingtype'] === 0, "$id unit grading");
    }
    if ($expected['image']) {
        check(count($actual['files']) === 1, "$id image count");
        $file = $actual['files'][0];
        foreach (['filename', 'sha256', 'size'] as $key) {
            check($file[$key] === $expected['image'][$key], "$id image $key");
        }
        check($file['mimetype'] === 'image/png', "$id image mimetype");
        $document = new DOMDocument();
        @$document->loadHTML('<?xml encoding="UTF-8">' . $actual['questiontext']);
        $image = $document->getElementsByTagName('img')->item(0);
        check($image && $image->getAttribute('alt') === $expected['image']['alt'], "$id image alt");
        check($image->getAttribute('src') === '@@PLUGINFILE@@/' . $file['filename'], "$id image reference");
    } else {
        check($actual['files'] === [], "$id no unexpected image");
    }
}

function grading_cases(array $expected, array $explicit): array {
    $type = $expected['type'];
    if (in_array($type, ['shortanswer', 'numerical'])) {
        check(!empty($explicit[$expected['id']]), $expected['id'] . ' explicit grading cases');
        return array_map(fn($case) => [
            'label' => $case['label'], 'response' => ['answer' => $case['answer']],
            'expected_fraction' => (float)$case['expected_fraction'],
        ], $explicit[$expected['id']]);
    }
    $cases = [];
    foreach ($expected['answers'] as $index => $answer) {
        if ($type === 'truefalse') {
            $response = ['answer' => $answer['text'] === 'true' ? 1 : 0];
        } elseif ($type === 'single_choice') {
            $response = ['answer' => $index];
        } else {
            $response = [];
            foreach ($expected['answers'] as $key => $_) {
                $response['choice' . $key] = ($index === $key) ? 1 : 0;
            }
        }
        $cases[] = ['label' => 'option-' . $index, 'response' => $response,
                    'expected_fraction' => max(0, (float)$answer['fraction'] / 100)];
    }
    if ($type === 'multiple_choice') {
        foreach (['all-positive', 'all-selected', 'only-negative'] as $label) {
            $response = [];
            $fraction = 0;
            foreach ($expected['answers'] as $key => $answer) {
                $selected = $label === 'all-selected' || ($label === 'all-positive' && (float)$answer['fraction'] > 0)
                    || ($label === 'only-negative' && (float)$answer['fraction'] < 0);
                $response['choice' . $key] = $selected ? 1 : 0;
                if ($selected) {
                    $fraction += (float)$answer['fraction'] / 100;
                }
            }
            $cases[] = ['label' => $label, 'response' => $response, 'expected_fraction' => min(1, max(0, $fraction))];
        }
    }
    return $cases;
}

function grade_real(int $qid, object $context, array $case): array {
    $usage = question_engine::make_questions_usage_by_activity('core_question', $context);
    $usage->set_preferred_behaviour('deferredfeedback');
    $question = question_bank::load_question($qid);
    if ($question instanceof qtype_multichoice_base) {
        $question->shuffleanswers = false;
    }
    $slot = $usage->add_question($question);
    $usage->start_all_questions();
    $definition = $usage->get_question($slot);
    [$directfraction, $state] = $definition->grade_response($case['response']);
    $usage->process_action($slot, $case['response']);
    $usage->finish_all_questions();
    question_engine::save_questions_usage_by_activity($usage);
    $reloaded = question_engine::load_questions_usage_by_activity($usage->get_id());
    $fraction = $reloaded->get_question_fraction($slot);
    near($fraction, $case['expected_fraction'], 'question_engine ' . $case['label']);
    near(max(0, $directfraction), $case['expected_fraction'], 'grade_response ' . $case['label']);
    return ['label' => $case['label'], 'expected_fraction' => $case['expected_fraction'],
            'direct_fraction' => (float)$directfraction, 'persisted_fraction' => (float)$fraction,
            'state' => (string)$reloaded->get_question_state($slot)];
}

function verify_consumer_normalization(): array {
    global $COURSE;
    // Independent synthetic probe: these transformations belong to the
    // external importer. The main Bank comparisons above remain strict.
    $xml = <<<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<quiz>
  <question type="category"><category><text>$course$/Normalização sintética</text></category></question>
  <question type="shortanswer">
    <name><text>  Nome sintético  </text></name>
    <idnumber>normalization-short</idnumber>
    <questiontext format="html"><text>&lt;p&gt;Texto sintético.&lt;/p&gt;</text></questiontext>
    <generalfeedback format="html"><text></text></generalfeedback>
    <defaultgrade>1</defaultgrade><penalty>0.334</penalty><usecase>1</usecase>
    <tags><tag><text>&lt;&gt;</text></tag><tag><text>A  B</text></tag><tag><text>A B</text></tag><tag><text>Tag</text></tag><tag><text>tag</text></tag></tags>
    <answer fraction="100" format="plain_text"><text>  ABC  </text><feedback format="html"><text></text></feedback></answer>
  </question>
</quiz>
XML;
    file_put_contents('/results/normalization-input.xml', $xml);
    $COURSE = new_course('normalization');
    $imported = importer($COURSE, '/results/normalization-input.xml');
    check(count($imported->questionids) === 1, 'normalization probe question count');
    $stored = snapshot($imported->questionids[0]);
    check($stored['name'] === 'Nome sintético', 'Moodle name trim normalization');
    check($stored['answers'][0]['text'] === 'ABC', 'Moodle shortanswer trim normalization');
    near($stored['penalty'], 0.3333333, 'Moodle near-one-third penalty normalization');
    $graded = grade_real($imported->questionids[0], context_course::instance($COURSE->id),
        ['label' => 'normalized-shortanswer', 'response' => ['answer' => 'ABC'], 'expected_fraction' => 1.0]);
    $canonical_tags = [];
    $raw_tags = [];
    foreach (core_tag_tag::get_item_tags('core_question', 'question', $imported->questionids[0]) as $tag) {
        $canonical_tags[] = $tag->name;
        $raw_tags[] = $tag->rawname;
    }
    sort($canonical_tags);
    sort($raw_tags);
    check($canonical_tags === ['a b', 'tag'], 'Moodle tag canonicalization and collisions');
    check($raw_tags === ['A B', 'tag'], 'Moodle tag raw names after collisions');
    return ['name_outer_spaces_removed' => true, 'shortanswer_outer_spaces_removed' => true,
            'penalty_input' => 0.334, 'penalty_persisted' => $stored['penalty'],
            'normalized_answer_engine_fraction' => $graded['persisted_fraction'],
            'tags_input' => ['<>', 'A  B', 'A B', 'Tag', 'tag'],
            'tags_canonical_persisted' => $canonical_tags, 'tags_raw_persisted' => $raw_tags,
            'empty_cleaned_tag_discarded' => true, 'whitespace_collision_merged' => true,
            'case_collision_merged' => true];
}

function verify_control_character_contract(): array {
    $probes = json_decode(file_get_contents('/results/control-probes.json'), true, 512, JSON_THROW_ON_ERROR);
    $results = [];
    foreach (['CR', 'LF', 'TAB', 'CRLF'] as $label) {
        $probe = $probes[$label];
        $rejected = in_array($label, ['CR', 'CRLF']);
        check($probe['validation'] === ($rejected ? 'rejected' : 'accepted'), 'control validation policy ' . $label);
        check($probe['xml_from_unvalidated_legacy_bank'] === $rejected, 'legacy counterexample provenance ' . $label);
        check($rejected === !empty($probe['diagnostics']), 'control rejection diagnostics ' . $label);
        // Real Moodle parser, intentionally without question import: CR banks
        // are rejected by the library. A legacy Bank bypasses validation only
        // to retain the external-consumer counterexample as executable evidence.
        $xml = xmlize(file_get_contents('/results/legacy-' . $label . '.xml'), 0, 'UTF-8', true);
        $questions = array_values(array_filter($xml['quiz']['#']['question'],
            fn($question) => $question['@']['type'] === 'shortanswer'));
        check(count($questions) === 1, 'legacy parser question count ' . $label);
        $pattern = $questions[0]['#']['answer'][0]['#']['text'][0]['#'];
        $actual_hex = bin2hex($pattern);
        check($actual_hex === $probe['expected_moodle_parser_hex'], 'actual Moodle control parser result ' . $label);
        $probe['moodle_parser_hex'] = $actual_hex;
        unset($probe['expected_moodle_parser_hex']);
        $results[$label] = $probe;
    }
    return ['consumer' => 'Moodle official core_xml_parser; no question import for legacy counterexamples',
            'contract' => 'shortanswer rejects CR including CRLF; LF and TAB remain accepted', 'patterns' => $results];
}

try {
    core\session\manager::set_user(get_admin());
    $model_fractions = array_map('floatval', json_decode(file_get_contents('/results/fractions.json'), true,
        512, JSON_THROW_ON_ERROR));
    $moodle_fractions = array_map(fn($value) => round((float)$value * 100, 5),
        array_keys(question_bank::fraction_options_full()));
    sort($model_fractions);
    sort($moodle_fractions);
    check(count($model_fractions) === count($moodle_fractions), 'Moodle fraction table count');
    foreach ($model_fractions as $index => $fraction) {
        near($moodle_fractions[$index], $fraction, 'Moodle fraction table item');
    }
    $expected = json_decode(file_get_contents('/results/expected.json'), true, 512, JSON_THROW_ON_ERROR);
    $explicit = json_decode(file_get_contents('/results/cases.json'), true, 512, JSON_THROW_ON_ERROR);
    $COURSE = new_course('initial');
    $context = context_course::instance($COURSE->id);
    $format = importer($COURSE, '/results/questions.xml');
    check(count($format->questionids) === count($expected), 'import question count');
    $snapshots = [];
    $ids = [];
    foreach ($format->questionids as $qid) {
        $snapshot = snapshot($qid);
        $snapshots[$snapshot['id']] = $snapshot;
        $ids[$snapshot['id']] = $qid;
    }
    $graded = [];
    foreach ($expected as $question) {
        check(isset($snapshots[$question['id']]), 'expected idnumber');
        verify_expected($snapshots[$question['id']], $question);
        $graded[$question['id']] = [];
        foreach (grading_cases($question, $explicit) as $case) {
            $graded[$question['id']][] = grade_real($ids[$question['id']], $context, $case);
        }
    }
    $questions = [];
    foreach ($format->questionids as $qid) {
        $question = question_bank::load_question_data($qid);
        $question->export_process = true;
        $questions[] = $question;
    }
    $export = new qformat_xml();
    $export->setCourse($COURSE);
    $export->setContexts([$context]);
    $export->setQuestions($questions);
    $export->setCattofile(true);
    $export->setContexttofile(true);
    check($export->exportpreprocess(), 'Moodle export preprocess');
    $xml = $export->exportprocess();
    file_put_contents('/results/moodle-reexport.xml', $xml);
    $COURSE = new_course('roundtrip');
    $roundtrip = importer($COURSE, '/results/moodle-reexport.xml');
    check(count($roundtrip->questionids) === count($expected), 'roundtrip question count');
    $again = [];
    foreach ($roundtrip->questionids as $qid) {
        $snapshot = snapshot($qid);
        $again[$snapshot['id']] = $snapshot;
    }
    ksort($snapshots);
    ksort($again);
    file_put_contents('/results/snapshots.json', json_encode($snapshots, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE) . "\n");
    file_put_contents('/results/roundtrip-snapshots.json', json_encode($again, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE) . "\n");
    check($snapshots === $again, 'semantic roundtrip snapshots');
    $normalization = verify_consumer_normalization();
    $control_contract = verify_control_character_contract();
    $evidence = ['status' => 'passed', 'consumer' => 'Moodle qformat_xml + question_bank + question_engine',
                 'runtime' => ['moodle_release' => $CFG->release, 'php_version' => PHP_VERSION,
                     'database' => $DB->get_dbfamily(), 'database_version' => $DB->get_server_info()['version']],
                 'question_count' => count($expected), 'grading_case_count' => array_sum(array_map('count', $graded)),
                 'roundtrip' => 'Moodle XML export reimported in a second course; equal persisted snapshots',
                 'checked_fields' => ['idnumber', 'types', 'names', 'category paths', 'HTML plain text', 'points',
                     'penalty', 'tags', 'answer text/patterns', 'fractions', 'feedback', 'numerical tolerances',
                     'case sensitivity', 'shuffle', 'image bytes/filename/MIME/alt/reference'],
                 'grading' => $graded, 'fraction_comparison_absolute_tolerance' => 0.000001,
                 'fraction_table_options_verified' => count($model_fractions),
                 'independent_consumer_normalization_probe' => $normalization,
                 'independent_control_character_contract_probe' => $control_contract];
    file_put_contents('/results/evidence.json', json_encode($evidence, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE) . "\n");
    echo "Moodle consumer assertions passed\n";
} catch (Throwable $error) {
    fwrite(STDERR, get_class($error) . ': ' . $error->getMessage() . "\n" . $error->getTraceAsString() . "\n");
    exit(1);
}
